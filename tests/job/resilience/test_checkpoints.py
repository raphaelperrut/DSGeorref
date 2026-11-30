"""Checkpoints reused only with a compatible spec and manifest (STORY-0083 #195, EPIC-066).

ADR-038: a checkpoint is reused only when hashes, schemas, inputs and versions are
compatible. Since jobs_v13 the handler declares them in a manifest; the server derives the
compatibility digest from its canonical text, and PostgreSQL checks the pair.
"""

import hashlib
import json
import re

import psycopg
import pytest
import yaml
from conftest import ACTOR, PROJECT, ROOT, expire, key, ready_now, rejected, sql
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.checkpoints import (
    DECISIONS,
    canonical,
    compat_digest,
)

IMAGE = hashlib.sha256(b"image-a").hexdigest()
V1 = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {"image": IMAGE},
      "schemas": {"plan": "1"}}  # fmt: skip
V2 = {**V1, "schemas": {"plan": "2"}}
CONTENT = hashlib.sha256(b"checkpoint bytes").hexdigest()


def one_unit(service, label):
    jobs, plans, _dsn = service
    jobs.create(ACTOR, PROJECT, key(label), plans.add(PROJECT, units=1), "direct")


def test_checkpoint_survives_a_lost_attempt_with_the_same_compatibility(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "resume")
    first = engine.acquire()
    assert engine.checkpoint(first, V1) is None  # nothing to reuse yet
    engine.save_checkpoint(first, V1, "checkpoints://unit/step-1", CONTENT)
    engine.save_checkpoint(first, V1, "checkpoints://unit/step-2", CONTENT)
    expire(dsn, first.unit_id)
    engine.recover()
    ready_now(dsn)
    second = engine.acquire()
    latest = engine.checkpoint(second, V1)  # latest compatible
    assert (latest["ref"], latest["content_digest"]) == ("checkpoints://unit/step-2", CONTENT)
    assert engine.checkpoint(second, V2) is None  # different schema: start from scratch
    # The lost attempt can neither write nor read checkpoints any more.
    rejected("lease_lost", engine.save_checkpoint, first, V1, "checkpoints://late", CONTENT)
    rejected("lease_lost", engine.checkpoint, first, V1)
    engine.succeed(second)
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoints") == [(2,)]


def test_the_server_derives_the_digest_from_the_canonical_manifest(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "canonical")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://unit/1", CONTENT)
    text = json.dumps(V1, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert canonical(V1) == text and compat_digest(text) == digest
    assert sql(dsn, "SELECT manifest, compat_digest, content_digest FROM jobs.checkpoints") == [
        (text, digest, CONTENT)
    ]
    # The same declaration in another key order is the same compatibility.
    reordered = dict(reversed(list(V1.items())))
    found = engine.checkpoint(lease, reordered)
    assert (found["ref"], found["compat_digest"]) == ("checkpoints://unit/1", digest)


@pytest.mark.parametrize(
    "changed",
    (
        {"format": "unit-state/2"},
        {"codeVersion": "1.0.1"},
        {"inputs": {"image": hashlib.sha256(b"image-b").hexdigest()}},
        {"inputs": {"image": IMAGE, "mask": IMAGE}},
        {"schemas": {"plan": "1", "anchors": "1"}},
    ),
)
def test_any_declared_change_starts_from_scratch(service, engine, changed):
    one_unit(service, "changed")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://unit/1", CONTENT)
    assert engine.checkpoint(lease, {**V1, **changed}) is None


@pytest.mark.parametrize(
    "manifest",
    (
        "a" * 64,  # the old opaque digest
        {k: v for k, v in V1.items() if k != "inputs"},
        {**V1, "extra": "x"},
        {**V1, "format": "Unit-State/1"},
        {**V1, "format": ""},
        {**V1, "codeVersion": "1.0.0 beta"},
        {**V1, "inputs": {"image": IMAGE.upper()}},
        {**V1, "inputs": {"Image": IMAGE}},
        {**V1, "inputs": [IMAGE]},
        {**V1, "inputs": {f"i{n}": IMAGE for n in range(65)}},
        {**V1, "schemas": {"plan": 1}},
        {**V1, "schemas": {"plan": "çã"}},
    ),
)
def test_untrusted_manifests_are_rejected(service, engine, manifest):
    _jobs, _plans, dsn = service
    one_unit(service, "bad-manifest")
    lease = engine.acquire()
    rejected("invalid_input", engine.save_checkpoint, lease, manifest, "checkpoints://x", CONTENT)
    rejected("invalid_input", engine.checkpoint, lease, manifest)
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoints") == [(0,)]


@pytest.mark.parametrize(
    ("ref", "content"),
    (
        ("/abs/path", CONTENT),
        ("", CONTENT),
        ("checkpoints://x", CONTENT.upper()),
        ("checkpoints://x", "short"),
    ),
)
def test_untrusted_refs_and_content_digests_are_rejected(service, engine, ref, content):
    _jobs, _plans, dsn = service
    one_unit(service, "bad-ref")
    rejected("invalid_input", engine.save_checkpoint, engine.acquire(), V1, ref, content)
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoints") == [(0,)]


def test_checkpoints_are_append_only_and_bound_to_the_running_attempt(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "bound")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://one", CONTENT)
    for statement in (
        "UPDATE jobs.checkpoints SET ref = 'checkpoints://other'",
        "DELETE FROM jobs.checkpoints",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(dsn, statement)
    forged = (
        "INSERT INTO jobs.checkpoints SELECT gen_random_uuid(), work_unit_id, attempt_id, "
        "{spec}, compat_digest, 'checkpoints://forged', now(), manifest, content_digest "
        "FROM jobs.checkpoints"
    )
    with pytest.raises(psycopg.errors.CheckViolation, match="running attempt of the same spec"):
        sql(dsn, forged.format(spec="repeat('0', 64)"))
    engine.succeed(lease)
    with pytest.raises(psycopg.errors.CheckViolation, match="running attempt"):
        sql(dsn, forged.format(spec="spec_digest"))  # the attempt is no longer running


FORGE = (
    "INSERT INTO jobs.checkpoints (id, work_unit_id, attempt_id, spec_digest, compat_digest, "
    "ref, created_at, manifest, content_digest) SELECT gen_random_uuid(), u.id, a.id, "
    "u.spec_digest, {compat}, 'checkpoints://forged', now(), {manifest}, {content} "
    "FROM jobs.work_units u JOIN jobs.attempts a ON a.work_unit_id = u.id AND a.state = 'running'"
)
TEXT = canonical(V1)


@pytest.mark.parametrize(
    ("compat", "manifest", "content", "violation"),
    (
        ("repeat('a', 64)", f"'{TEXT}'", f"'{CONTENT}'", "checkpoints_manifest_digest"),
        (f"'{compat_digest(TEXT)}'", f"'{TEXT}'", "NULL", "checkpoints_manifest_pair"),
        (f"'{compat_digest(TEXT)}'", f"'{TEXT}'", "'xyz'", "checkpoints_content_digest"),
        (f"'{compat_digest('[]')}'", "'[]'", f"'{CONTENT}'", "checkpoints_manifest_text"),
        ("repeat('a', 64)", "NULL", "NULL", "declares its compatibility manifest"),
    ),
)
def test_postgresql_refuses_a_checkpoint_that_does_not_match_its_manifest(
    service, engine, compat, manifest, content, violation
):
    _jobs, _plans, dsn = service
    one_unit(service, "forged")
    engine.acquire()
    statement = FORGE.format(compat=compat, manifest=manifest, content=content)
    with pytest.raises(psycopg.errors.CheckViolation, match=violation):
        sql(dsn, statement)


def test_a_checkpoint_without_a_manifest_is_never_reused(service, engine):
    """Rows written before jobs_v13 have no manifest: the reuse query skips them."""
    _jobs, _plans, dsn = service
    one_unit(service, "legacy")
    lease = engine.acquire()
    with psycopg.connect(dsn) as connection:
        connection.execute("SET session_replication_role = replica")  # as v3 wrote them
        connection.execute(FORGE.format(compat=f"'{compat_digest(TEXT)}'", manifest="NULL",
                                        content="NULL"))  # fmt: skip
    assert engine.checkpoint(lease, V1) is None


def verifier_of(contents):
    def verify(ref):
        return contents[ref]

    return verify


@pytest.mark.parametrize(
    ("verifier", "restored", "outcome"),
    (
        (None, None, "unverified"),  # fail-closed: nothing can confirm the content
        (verifier_of({"checkpoints://unit/1": CONTENT}), "checkpoints://unit/1", "reused"),
        (verifier_of({"checkpoints://unit/1": "0" * 64}), None, "digest_mismatch"),  # changed
        (verifier_of({}), None, "digest_mismatch"),  # unreadable content
    ),
)
def test_the_runner_reuses_only_content_it_can_verify(service, engine, verifier, restored, outcome):
    _jobs, _plans, dsn = service
    one_unit(service, "verified")
    engine.save_checkpoint(engine.acquire(), V1, "checkpoints://unit/1", CONTENT)
    expire(dsn, sql(dsn, "SELECT id FROM jobs.work_units")[0][0])
    engine.recover()
    ready_now(dsn)
    seen = []

    def handler(envelope, context):
        seen.append(context.restore(V1))
        return "artifacts://unit/out"

    Runner(engine, {"classic.match": handler}, verifier=verifier).run_once()
    assert seen == [restored]
    assert sql(dsn, "SELECT state FROM jobs.work_units") == [("succeeded",)]
    # The evidence names the attempt that asked and the checkpoint it judged (EPIC-066 Lote 2).
    assert sql(
        dsn,
        "SELECT d.outcome, d.checkpoint_id = c.id, d.mismatch, d.compat_digest = c.compat_digest,"
        " a.number FROM jobs.checkpoint_decisions d JOIN jobs.checkpoints c ON true "
        "JOIN jobs.attempts a ON a.id = d.attempt_id",
    ) == [(outcome, True, [], True, 2)]


def decisions(dsn):
    return sql(dsn, "SELECT outcome, checkpoint_id, mismatch FROM jobs.checkpoint_decisions "
               "ORDER BY decided_at, id")  # fmt: skip


def test_a_restore_without_any_checkpoint_records_none(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "none")
    assert engine.checkpoint(engine.acquire(), V1) is None
    assert decisions(dsn) == [("none", None, [])]


def test_an_incompatible_restore_names_what_differs(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "incompatible")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://unit/1", CONTENT)
    other = hashlib.sha256(b"image-b").hexdigest()
    declared = {**V1, "codeVersion": "2.0.0", "inputs": {"image": other, "mask": other},
                "schemas": {}}  # fmt: skip
    assert engine.checkpoint(lease, declared) is None
    (saved,) = sql(dsn, "SELECT id FROM jobs.checkpoints")[0]
    assert decisions(dsn) == [
        ("incompatible", saved, ["codeVersion", "inputs.image", "inputs.mask", "schemas.plan"])
    ]


def test_a_compatible_candidate_is_recorded_only_once_judged(service, engine):
    """The engine leaves the verdict on a candidate to whoever reads its content."""
    _jobs, _plans, dsn = service
    one_unit(service, "candidate")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://unit/1", CONTENT)
    found = engine.checkpoint(lease, V1)
    assert decisions(dsn) == []
    rejected("invalid_input", engine.checkpoint_decided, lease, found, "none")
    rejected("invalid_input", engine.checkpoint_decided, lease, found, "incompatible")
    engine.checkpoint_decided(lease, found, "reused")
    assert decisions(dsn) == [("reused", found["id"], [])]
    engine.succeed(lease)
    rejected("lease_lost", engine.checkpoint_decided, lease, found, "reused")


DECIDE = (
    "INSERT INTO jobs.checkpoint_decisions (id, attempt_id, work_unit_id, checkpoint_id, "
    "compat_digest, outcome, mismatch, decided_at) SELECT gen_random_uuid(), a.id, "
    "{unit}, {checkpoint}, repeat('a', 64), {outcome}, {mismatch}, now() FROM jobs.attempts a "
    "WHERE a.state = {state}"
)


@pytest.mark.parametrize(
    ("values", "violation"),
    (
        ({"outcome": "'maybe'"}, "checkpoint_decisions_outcome_check"),
        ({"outcome": "'reused'", "checkpoint": "NULL"}, "checkpoint_decisions_reference"),
        ({"outcome": "'none'"}, "checkpoint_decisions_reference"),
        ({"outcome": "'incompatible'"}, "checkpoint_decisions_mismatch"),
        ({"outcome": "'reused'", "mismatch": "'{format}'"}, "checkpoint_decisions_mismatch"),
        ({"state": "'succeeded'"}, "running attempt of its unit"),
        ({"unit": "gen_random_uuid()"}, "checkpoint_decisions_work_unit_id_fkey|running attempt"),
        ({"checkpoint": "(SELECT id FROM jobs.checkpoints WHERE ref = 'checkpoints://other')"},
         "checkpoint of its own unit"),
    ),
)  # fmt: skip
def test_postgresql_guards_the_restore_evidence(service, engine, values, violation):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("guard"), plans.add(PROJECT, units=2), "direct")
    done = engine.acquire()
    engine.save_checkpoint(done, V1, "checkpoints://other", CONTENT)
    engine.succeed(done)
    running = engine.acquire()
    engine.save_checkpoint(running, V1, "checkpoints://mine", CONTENT)
    fields = {
        "unit": "a.work_unit_id",
        "checkpoint": "(SELECT id FROM jobs.checkpoints WHERE ref = 'checkpoints://mine')",
        "outcome": "'reused'",
        "mismatch": "'{}'",
        "state": "'running'",
        **values,
    }
    with pytest.raises(psycopg.Error, match=violation):
        sql(dsn, DECIDE.format(**fields))
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoint_decisions") == [(0,)]


def test_the_restore_evidence_is_append_only(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "append-only")
    engine.checkpoint(engine.acquire(), V1)
    for statement in (
        "UPDATE jobs.checkpoint_decisions SET outcome = 'reused'",
        "DELETE FROM jobs.checkpoint_decisions",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(dsn, statement)
    assert decisions(dsn) == [("none", None, [])]


def test_one_list_of_outcomes_in_code_database_and_api(service):
    _jobs, _plans, dsn = service
    (definition,) = sql(
        dsn,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conname = 'checkpoint_decisions_outcome_check'",
    )[0]
    assert set(re.findall(r"'([a-z_]+)'::text", definition)) == set(DECISIONS)
    spec = yaml.safe_load((ROOT / "contracts/http/openapi.yaml").read_text(encoding="utf-8"))
    outcome = spec["components"]["schemas"]["CheckpointDecision"]["properties"]["outcome"]
    assert outcome["x-extensible-enum"] == list(DECISIONS)
    assert "enum" not in outcome  # a later outcome must not break clients
