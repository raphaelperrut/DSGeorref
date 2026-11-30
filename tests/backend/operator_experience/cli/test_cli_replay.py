"""EPIC-104 Lote 3: `dsgeorref ops replay` replays scheduler decisions offline.

The command reads a file of snapshots and profiles and prints the scheduler-replay/1
report; it needs no configuration, database, broker or token. The snapshots here are
made by the same domain functions the governor and the engine use.
"""

import copy
import io
import json
import uuid
from datetime import UTC, datetime

import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    contract_document,
    resource_document,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import Candidate, Contention
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import (
    Capacity,
    Demand,
    ResourceProfile,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import (
    AdmissionInput,
    admission,
    admission_snapshot,
    profile_ref,
    retry_snapshot,
)
from dsgeorref.contexts.operator_experience.adapters.cli import main

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
GIB = 1024**3


def refuse(_env):
    raise AssertionError("ops replay opens no session")


def context(profiles):
    plan = {"planId": str(uuid.uuid4()), "planVersion": "1.0.0", "specDigest": "a" * 64}
    return {"profiles": profiles, "plan": plan, "runner": {"owner": "w", "executionMode": "direct"}}


def recorded():
    """An admission and a retry decision, as this version records them."""
    document, contract = resource_document(), contract_document()
    retry = {"version": contract["version"], "retry": contract["retry"]}
    budget = Demand(64 * GIB, 64000, 512 * GIB, 0)
    who = Candidate(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "standard", None, "normal")
    view = Contention(Demand(), Demand(), Demand())
    given = AdmissionInput("test.ok", who, view, Capacity(NOW, budget), {}, NOW)
    outcome = admission(ResourceProfile.load(document), given)
    first = admission_snapshot(given, outcome, context({"resource": profile_ref(document)}))
    target, delay = RetryPolicy.load(contract["retry"]).decide("transient", 1)
    second = retry_snapshot(
        "transient", 1, target, delay, NOW, context({"retry": profile_ref(retry)})
    )
    return [first, second]


def replay(tmp_path, document, *options):
    path = tmp_path / "bundle.json"
    path.write_text(document if isinstance(document, str) else json.dumps(document))
    out, err = io.StringIO(), io.StringIO()
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    code = main.main(["ops", "replay", str(path), *options], env, out, err, session=refuse)
    return code, out.getvalue(), err.getvalue()


def test_equivalent_decisions_exit_zero_with_the_report(tmp_path):
    code, out, err = replay(tmp_path, {"snapshots": recorded()})
    assert (code, err) == (0, "")
    report = json.loads(out)
    assert report["schema"] == "scheduler-replay/1" and report["decisions"] == 2
    assert report["counts"]["equivalent"] == 2 and report["firstDivergence"] is None


def test_a_divergence_exits_three_and_names_it(tmp_path):
    snapshots = recorded()
    snapshots[1]["outcome"]["target"] = "failed"
    code, out, _err = replay(tmp_path, {"snapshots": snapshots})
    report = json.loads(out)
    assert code == 3 and report["firstDivergence"]["classification"] == "code_change"


def test_another_profile_is_replayed_as_a_what_if(tmp_path):
    tight = copy.deepcopy(resource_document())
    tight["classes"]["standard"]["memory_bytes"] = 10**15
    profile = tmp_path / "tight.json"
    profile.write_text(json.dumps(tight))
    code, out, _err = replay(tmp_path, {"snapshots": recorded()}, "--profile", str(profile))
    report = json.loads(out)
    assert code == 3 and report["whatIf"] == profile_ref(tight)
    assert report["firstDivergence"]["classification"] == "profile_change"
    assert report["firstDivergence"]["computed"]["reason"] == "memory"


def test_profiles_carried_in_the_file_are_used(tmp_path):
    older = copy.deepcopy(resource_document())
    older["version"] = "0.9.0"  # a profile this version no longer ships
    snapshots = recorded()
    snapshots[0]["profiles"]["resource"] = profile_ref(older)
    without, _, _ = replay(tmp_path, {"snapshots": snapshots})
    carried = {"snapshots": snapshots, "profiles": [{"kind": "resource", "document": older}]}
    code, out, _err = replay(tmp_path, carried)
    assert (without, code) == (3, 0)
    assert json.loads(out)["counts"]["equivalent"] == 2


@pytest.mark.parametrize(
    "document",
    (
        "{not json",
        {"snapshots": "x"},
        {"profiles": []},
        {"snapshots": [], "profiles": [{"kind": "other", "document": {}}]},
        {"snapshots": [], "profiles": [{"kind": "resource", "document": {"version": "1"}}]},
    ),
)
def test_an_unusable_file_exits_one(tmp_path, document):
    code, out, err = replay(tmp_path, document)
    assert (code, out) == (1, "")
    assert err.strip() == "o arquivo não é um conjunto de snapshots e profiles do scheduler"


def test_a_missing_file_exits_one(tmp_path):
    out, err = io.StringIO(), io.StringIO()
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    argv = ["ops", "replay", str(tmp_path / "absent.json")]
    assert main.main(argv, env, out, err, session=refuse) == 1


def signed_bundle(private):
    """A scheduler bundle of the recorded decisions, signed as an installation signs it."""
    from dsgeorref.contexts.job_orchestration.adapters.jobs.bundling import profile_documents
    from dsgeorref.contexts.job_orchestration.adapters.jobs.signing import sign
    from dsgeorref.contexts.job_orchestration.domain.jobs.bundle import assemble, pseudonym

    job = {"id": uuid.uuid4(), "project_id": uuid.uuid4(), "state": "succeeded",
           "created_at": NOW}  # fmt: skip
    document = assemble(job, recorded(), profile_documents(), pseudonym(b"salt"), NOW)
    return sign(document, private)


def test_a_signed_bundle_is_verified_before_it_is_replayed(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public = tmp_path / "key.pub"
    public.write_bytes(
        private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    document = signed_bundle(private)
    code, out, err = replay(tmp_path, {"data": document}, "--public-key", str(public))
    assert (code, err) == (0, "") and json.loads(out)["counts"]["equivalent"] == 2
    tampered = copy.deepcopy(document)
    tampered["snapshots"][1]["outcome"]["delaySeconds"] = 1  # digest no longer holds
    code, out, err = replay(tmp_path, tampered)
    assert (code, out) == (1, "")
    assert err.strip() == "o digest ou a assinatura do bundle não confere; nada foi refeito"
    other = Ed25519PrivateKey.generate().public_key()
    public.write_bytes(
        other.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    code, _out, _err = replay(tmp_path, document, "--public-key", str(public))
    assert code == 1  # another key does not verify it
