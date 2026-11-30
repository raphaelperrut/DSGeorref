"""The lifecycle of checkpoints in BC-010 (EPIC-066 Lote 3, ADR-038, decisions 4 and 5).

A checkpoint is released once, append-only, with a reason; a released checkpoint is never
reused, and each release is a CheckpointReleased job event for BC-013, which owns the content.
"""

import re
import time

import psycopg
import pytest
from conftest import ACTOR, PROJECT, key, ready_now, rejected, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.application.jobs.checkpointing import _release
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.domain.jobs.checkpoints import RELEASE_REASONS
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy

V1 = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}
V2 = {**V1, "codeVersion": "2.0.0"}
CONTENT = "c" * 64


def one_unit(service, label, units=1):
    jobs, plans, _dsn = service
    return jobs.create(ACTOR, PROJECT, key(label), plans.add(PROJECT, units=units), "direct")


def releases(dsn):
    return sql(
        dsn,
        "SELECT c.ref, r.reason FROM jobs.checkpoint_releases r "
        "JOIN jobs.checkpoints c ON c.id = r.checkpoint_id ORDER BY c.created_at, c.id",
    )


def released_events(dsn):
    return sql(
        dsn,
        "SELECT payload->>'ref', payload->>'reason', payload->>'checkpointId' = c.id::text, "
        "payload->>'unitId' = c.work_unit_id::text FROM jobs.job_events e "
        "JOIN jobs.checkpoints c ON c.ref = e.payload->>'ref' "
        "WHERE e.type = 'CheckpointReleased' ORDER BY e.sequence",
    )


def outcomes(dsn):
    return sql(dsn, "SELECT outcome FROM jobs.checkpoint_decisions ORDER BY decided_at, id")


def test_a_newer_checkpoint_supersedes_the_older_ones_of_its_unit(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "supersede")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://unit/1", CONTENT)
    engine.save_checkpoint(lease, V2, "checkpoints://unit/2", CONTENT)
    engine.save_checkpoint(lease, V2, "checkpoints://unit/3", CONTENT)
    assert releases(dsn) == [
        ("checkpoints://unit/1", "superseded"),
        ("checkpoints://unit/2", "superseded"),
    ]
    assert released_events(dsn) == [
        ("checkpoints://unit/1", "superseded", True, True),
        ("checkpoints://unit/2", "superseded", True, True),
    ]
    # The newest is the one to reuse; the older compatible one was released.
    assert engine.checkpoint(lease, V2)["ref"] == "checkpoints://unit/3"
    assert engine.checkpoint(lease, V1) is None
    assert outcomes(dsn) == [("released",)]


def test_closed_units_release_their_checkpoints_once(service, engine):
    jobs, _plans, dsn = service
    job = one_unit(service, "closed", units=2)
    done, cancelled = engine.acquire(), engine.acquire()
    engine.save_checkpoint(done, V1, "checkpoints://done", CONTENT)
    engine.save_checkpoint(cancelled, V1, "checkpoints://cancelled", CONTENT)
    engine.succeed(done, "artifacts://done")
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    engine.stop(cancelled)
    assert jobs.get(job["id"])["state"] == "partial"
    assert engine.recover()["released"] == 2
    assert releases(dsn) == [
        ("checkpoints://done", "unit_closed"),
        ("checkpoints://cancelled", "unit_closed"),
    ]
    assert engine.release_checkpoints() == 0  # once
    assert [row[:2] for row in released_events(dsn)] == releases(dsn)


def test_a_terminal_job_keeps_its_checkpoints_for_the_retention(service):
    jobs, plans, dsn = service
    engine = Engine(PostgresJobsUnitOfWork(dsn), "w", RetryPolicy(), 60, checkpoint_retention=1)
    job = jobs.create(ACTOR, PROJECT, key("retention"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://kept", CONTENT)
    engine.fail(lease, "permanent", "bad_input")
    assert jobs.get(job["id"])["state"] == "failed"
    assert engine.release_checkpoints() == 0  # the failed unit may still be resumed
    time.sleep(1.2)
    assert engine.release_checkpoints() == 1
    assert releases(dsn) == [("checkpoints://kept", "retention")]
    # A resume after the retention starts from scratch, and says why.
    jobs.resume(ACTOR, job["id"], key("resume"))
    ready_now(dsn)
    assert engine.checkpoint(engine.acquire(), V1) is None
    assert outcomes(dsn) == [("released",)]


def test_an_open_job_keeps_the_checkpoints_of_its_open_units(service):
    _jobs, _plans, dsn = service
    engine = Engine(PostgresJobsUnitOfWork(dsn), "w", RetryPolicy(), 60, checkpoint_retention=1)
    one_unit(service, "open")
    engine.save_checkpoint(engine.acquire(), V1, "checkpoints://open", CONTENT)
    time.sleep(1.2)
    assert engine.release_checkpoints() == 0
    assert releases(dsn) == []


def test_checkpoints_without_a_manifest_are_released_as_legacy(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "legacy")
    engine.acquire()
    with psycopg.connect(dsn) as connection:
        connection.execute("SET session_replication_role = replica")  # as v3 wrote them
        connection.execute(
            "INSERT INTO jobs.checkpoints (id, work_unit_id, attempt_id, spec_digest, "
            "compat_digest, ref, created_at) SELECT gen_random_uuid(), u.id, a.id, "
            "u.spec_digest, repeat('a', 64), 'checkpoints://legacy', now() "
            "FROM jobs.work_units u JOIN jobs.attempts a ON a.work_unit_id = u.id"
        )
    assert engine.release_checkpoints() == 1
    assert releases(dsn) == [("checkpoints://legacy", "legacy_without_manifest")]


def test_the_first_sweeper_wins(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "twice")
    engine.save_checkpoint(engine.acquire(), V1, "checkpoints://once", CONTENT)
    (checkpoint,) = sql(dsn, "SELECT id FROM jobs.checkpoints")[0]
    with PostgresJobsUnitOfWork(dsn)() as store:
        now = store.now()
        assert store.release(checkpoint, "unit_closed", now) is True
        assert store.release(checkpoint, "retention", now) is False
    assert releases(dsn) == [("checkpoints://once", "unit_closed")]


def test_a_sweeper_that_lost_the_race_publishes_nothing(service, engine):
    """The row released between the sweeper's read and its insert: no second event."""
    _jobs, _plans, dsn = service
    one_unit(service, "lost-race")
    engine.save_checkpoint(engine.acquire(), V1, "checkpoints://raced", CONTENT)
    (row,) = sql(dsn, "SELECT id, ref, work_unit_id FROM jobs.checkpoints")
    checkpoint = {"id": row[0], "ref": row[1], "work_unit_id": row[2]}
    (job_id,) = sql(dsn, "SELECT job_id FROM jobs.work_units")[0]
    with PostgresJobsUnitOfWork(dsn)() as store:
        now = store.now()
        assert _release(store, job_id, checkpoint, "unit_closed", now) is True
        assert _release(store, job_id, checkpoint, "retention", now) is False
    assert released_events(dsn) == [("checkpoints://raced", "unit_closed", True, True)]


def test_a_checkpoint_released_while_its_content_was_read_is_not_reused(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "race")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://read", CONTENT)
    found = engine.checkpoint(lease, V1)
    sql(
        dsn,
        "INSERT INTO jobs.checkpoint_releases VALUES (%s, 'retention', now())",
        (found["id"],),
    )
    assert engine.checkpoint_decided(lease, found, "reused") == "released"
    assert outcomes(dsn) == [("released",)]
    rejected("invalid_input", engine.checkpoint_decided, lease, found, "released")


def test_postgresql_never_lets_a_released_checkpoint_be_reused(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "guard")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://old", CONTENT)
    engine.save_checkpoint(lease, V1, "checkpoints://new", CONTENT)
    reuse = (
        "INSERT INTO jobs.checkpoint_decisions SELECT gen_random_uuid(), a.id, a.work_unit_id, "
        "c.id, c.compat_digest, 'reused', '{}', now() FROM jobs.attempts a "
        "JOIN jobs.checkpoints c ON c.ref = 'checkpoints://old'"
    )
    with pytest.raises(psycopg.errors.CheckViolation, match="never reused"):
        sql(dsn, reuse)
    for statement, error in (
        ("UPDATE jobs.checkpoint_releases SET reason = 'retention'", psycopg.errors.CheckViolation),
        ("DELETE FROM jobs.checkpoint_releases", psycopg.errors.CheckViolation),
        (
            "INSERT INTO jobs.checkpoint_releases SELECT id, 'forgotten', now() "
            "FROM jobs.checkpoints WHERE ref = 'checkpoints://new'",
            psycopg.errors.CheckViolation,
        ),
    ):
        with pytest.raises(error):
            sql(dsn, statement)
    assert releases(dsn) == [("checkpoints://old", "superseded")]


def test_one_list_of_release_reasons_in_code_and_database(service):
    _jobs, _plans, dsn = service
    (definition,) = sql(
        dsn,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conname = 'checkpoint_releases_reason_check'",
    )[0]
    assert set(re.findall(r"'([a-z_]+)'::text", definition)) == set(RELEASE_REASONS)
