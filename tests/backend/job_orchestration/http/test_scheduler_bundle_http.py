"""EPIC-104 Lote 4 (REQ-SRP-004, ADR-061): the scheduler bundle of a job.

Administrators export a job's scheduler decisions, redacted and signed with the
installation's Ed25519 key, and replay them offline. Nothing is stored, so nothing is
retained here; other jobs and projects appear only under pseudonyms.
"""

import copy
import hashlib
import json

import psycopg
import pytest
import yaml
from conftest import ROOT
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
from dsgeorref.contexts.job_orchestration.adapters.jobs import replaying
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.adapters.jobs.signing import (
    load_private,
    load_public,
    signer_from,
    verify,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs import bundle as bundles
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import profile_ref
from jsonschema import Draft202012Validator

OPENAPI = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
PEM = (serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8)


def validate(name, document):
    schema = {**OPENAPI["components"]["schemas"][name], "components": OPENAPI["components"]}
    Draft202012Validator(schema).validate(document)


@pytest.fixture
def key(tmp_path, monkeypatch):
    private = Ed25519PrivateKey.generate()
    path = tmp_path / "signing.pem"
    path.write_bytes(private.private_bytes(*PEM, serialization.NoEncryption()))
    monkeypatch.setenv("DSGEOREF_BUNDLE_SIGNING_KEY", str(path))
    return private


def public_file(tmp_path, private):
    path = tmp_path / "signing.pub"
    path.write_bytes(
        private.public_key().public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
        )
    )
    return path


def contended(api):
    """Job B waits in another project; job A is admitted while B waits: A's admission
    snapshot shows B's stage in the governor's view."""
    other, mine = api.project(), api.project(editor="editor")
    waiting = api.create("admin", other, units=1).json()["data"]["jobId"]
    blind = build_engine(api.env.dsn, "blind", governor=Governor(resource_profile(), lambda: None))
    assert blind.acquire() is None  # B defers: no capacity snapshot for this engine
    job = api.create("admin", mine, units=1).json()["data"]["jobId"]
    engine = build_engine(api.env.dsn, "bundle")
    lease = engine.acquire()
    assert lease is not None and str(lease.job_id) == job
    engine.succeed(lease, f"artifacts://{lease.unit_id}")
    return job, mine, waiting, other


def counts(api):
    with psycopg.connect(api.env.dsn) as connection:
        return connection.execute(
            "SELECT (SELECT count(*) FROM jobs.job_events), (SELECT count(*) FROM jobs.outbox)"
        ).fetchone()


def get(api, who, job):
    return api.http.get(f"/api/v1/admin/jobs/{job}/scheduler-bundle", headers=api.headers(who))


def test_signed_redacted_retained_scheduler_reproduction_bundle_limits(api, key, tmp_path):
    """REQ-SRP-004 canonical evidence."""
    job, project, waiting, other = contended(api)
    before = counts(api)
    response = get(api, "admin", job)
    assert response.status_code == 200, response.body
    validate("GetAdminJobsJobidSchedulerBundleResponse", response.json())
    document = response.json()["data"]
    # Signed by the installation key, over the canonical JSON; the digest holds.
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    assert document["signature"]["keyId"] == hashlib.sha256(raw).hexdigest()
    assert verify(document, key.public_key())
    # Redacted: the other job, its stage and project only under pseudonyms.
    text = response.body.decode()
    view = document["snapshots"][0]["input"]["view"]["waiting"]
    assert [entry["jobId"].startswith("anon-") for entry in view] == [True]
    assert waiting not in text and str(other) not in text
    assert job in text and str(project) in text
    assert "plan://" not in text and "artifacts://" not in text  # no payload or result
    # It carries every profile its snapshots name, so it replays without this version.
    named = {ref["digest"] for snap in document["snapshots"] for ref in snap["profiles"].values()}
    carried = {profile_ref(p["document"])["digest"]: p["kind"] for p in document["profiles"]}
    kinds = {kind for snap in document["snapshots"] for kind in snap["profiles"]}
    assert set(carried) == named and set(carried.values()) == kinds == {"resource"}
    # Limits, and nothing kept: the export writes no event and no outbox row.
    assert document["limits"] == {"maxSnapshots": bundles.MAX_SNAPSHOTS, "truncated": False}
    assert counts(api) == before
    # The bundle replays offline, pseudonyms and all, after its signature is verified.
    path = tmp_path / "bundle.json"
    path.write_text(response.body.decode())
    report, code = replaying.replay_file(path, public_key=public_file(tmp_path, key))
    assert (code, report["counts"]["equivalent"]) == (0, len(document["snapshots"]))


def test_a_changed_bundle_does_not_verify(api, key, tmp_path):
    job, *_ = contended(api)
    document = get(api, "admin", job).json()["data"]
    tampered = copy.deepcopy(document)
    tampered["snapshots"][0]["outcome"]["reason"] = "memory"
    assert not verify(tampered, key.public_key())  # the digest no longer holds
    rehashed = copy.deepcopy(tampered)
    rehashed["integrity"]["digest"] = bundles.digest(rehashed)
    assert not verify(rehashed, key.public_key())  # nor the signature
    assert not verify(document, Ed25519PrivateKey.generate().public_key())  # another key
    path = tmp_path / "tampered.json"
    for changed, public in ((tampered, None), (rehashed, public_file(tmp_path, key))):
        path.write_text(json.dumps({"data": changed}))
        with pytest.raises(replaying.UnverifiedBundle):
            replaying.replay_file(path, public_key=public)


def test_only_administrators_read_a_bundle(api, key):
    job, *_ = contended(api)
    response = get(api, "editor", job)  # an editor of the job's own project
    assert (response.status_code, response.json()["code"]) == (403, "forbidden")


def test_an_unknown_job_is_not_found(api, key):
    response = get(api, "admin", "00000000-0000-4000-8000-000000000000")
    assert (response.status_code, response.json()["code"]) == (404, "not_found")


def test_without_a_key_no_bundle_leaves(api, monkeypatch):
    monkeypatch.delenv("DSGEOREF_BUNDLE_SIGNING_KEY", raising=False)
    job, *_ = contended(api)
    response = get(api, "admin", job)
    assert (response.status_code, response.json()["code"]) == (412, "precondition_failed")


def test_a_bundle_never_carries_more_than_its_limit(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_SNAPSHOTS", 2)
    job = {"id": "j", "project_id": "p", "state": "succeeded", "created_at": _now()}
    snapshots = [{"schema": "scheduler-snapshot/1", "kind": "retry"} for _ in range(3)]
    document = bundles.assemble(job, snapshots, [], bundles.pseudonym(b"s"), _now())
    assert len(document["snapshots"]) == 2 and document["limits"]["truncated"] is True


def _now():
    from datetime import UTC, datetime

    return datetime(2026, 11, 30, tzinfo=UTC)


@pytest.mark.parametrize("passphrase", [None, b"segredo"])
def test_the_installation_key_may_be_pem_or_openssh(tmp_path, passphrase):
    private = Ed25519PrivateKey.generate()
    crypt = (
        serialization.NoEncryption()
        if passphrase is None
        else serialization.BestAvailableEncryption(passphrase)
    )
    env = {} if passphrase is None else {"DSGEOREF_BUNDLE_SIGNING_PASSPHRASE": passphrase.decode()}
    expected = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    forms = {"pkcs8": serialization.PrivateFormat.PKCS8}
    if passphrase is None:  # an OpenSSH key under a passphrase needs bcrypt (see below)
        forms["openssh"] = serialization.PrivateFormat.OpenSSH
    for name, form in forms.items():
        encoding = serialization.Encoding.PEM
        path = tmp_path / f"key-{name}"
        path.write_bytes(private.private_bytes(encoding, form, crypt))
        loaded = signer_from({"DSGEOREF_BUNDLE_SIGNING_KEY": str(path), **env})
        raw = loaded.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        assert raw == expected
    assert signer_from({}) is None


def test_only_ed25519_keys_are_accepted(tmp_path):
    rsa = generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(ValueError):
        load_private(rsa.private_bytes(*PEM, serialization.NoEncryption()))
    with pytest.raises(ValueError):
        load_public(
            rsa.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )


def test_an_openssh_key_under_a_passphrase_asks_for_pem(monkeypatch):
    """Such a key needs bcrypt, which the product does not ship: say to convert it. (A real
    one cannot be made here without bcrypt, nor kept in the repository as a fixture.)"""
    from cryptography.exceptions import UnsupportedAlgorithm
    from dsgeorref.contexts.job_orchestration.adapters.jobs import signing

    def needs_bcrypt(data, password):
        raise UnsupportedAlgorithm("Need bcrypt module")

    monkeypatch.setattr(signing.serialization, "load_ssh_private_key", needs_bcrypt)
    # Only the marker the loader looks for; never a key block (the secret scan reads tests).
    data = b"OPENSSH " + b"PRIVATE KEY"
    with pytest.raises(ValueError, match="use PEM PKCS#8"):
        load_private(data, b"segredo")
