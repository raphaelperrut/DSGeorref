"""STORY-0083 (#195): checkpoints reused only with a compatible spec and digest (ADR-038)."""

import hashlib

import psycopg
import pytest
from conftest import ACTOR, PROJECT, expire, key, ready_now, rejected, sql

V1 = hashlib.sha256(b"inputs-a|schema-1|code-1").hexdigest()
V2 = hashlib.sha256(b"inputs-a|schema-2|code-1").hexdigest()


def test_checkpoint_survives_a_lost_attempt_with_the_same_compatibility(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("resume"), plans.add(PROJECT, units=1), "direct")
    first = engine.acquire()
    assert engine.checkpoint(first, V1) is None  # nothing to reuse yet
    engine.save_checkpoint(first, V1, "checkpoints://unit/step-1")
    engine.save_checkpoint(first, V1, "checkpoints://unit/step-2")
    expire(dsn, first.unit_id)
    engine.recover()
    ready_now(dsn)
    second = engine.acquire()
    assert engine.checkpoint(second, V1) == "checkpoints://unit/step-2"  # latest compatible
    assert engine.checkpoint(second, V2) is None  # different schema: start from scratch
    # The lost attempt can neither write nor read checkpoints any more.
    rejected("lease_lost", engine.save_checkpoint, first, V1, "checkpoints://late")
    rejected("lease_lost", engine.checkpoint, first, V1)
    engine.succeed(second)
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoints") == [(2,)]


@pytest.mark.parametrize(
    "compat,ref",
    (("short", "checkpoints://x"), (V1.upper(), "checkpoints://x"), (V1, "/abs/path"), (V1, "")),
)
def test_untrusted_checkpoints_are_rejected(service, engine, compat, ref):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("bad"), plans.add(PROJECT, units=1), "direct")
    rejected("invalid_input", engine.save_checkpoint, engine.acquire(), compat, ref)
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoints") == [(0,)]


def test_checkpoints_are_append_only_and_bound_to_the_running_attempt(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("bound"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    engine.save_checkpoint(lease, V1, "checkpoints://one")
    for statement in (
        "UPDATE jobs.checkpoints SET ref = 'checkpoints://other'",
        "DELETE FROM jobs.checkpoints",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            sql(dsn, statement)
    forged = (
        "INSERT INTO jobs.checkpoints SELECT gen_random_uuid(), work_unit_id, attempt_id, "
        "{spec}, compat_digest, 'checkpoints://forged', now() FROM jobs.checkpoints"
    )
    with pytest.raises(psycopg.errors.CheckViolation, match="running attempt of the same spec"):
        sql(dsn, forged.format(spec="repeat('0', 64)"))
    engine.succeed(lease)
    with pytest.raises(psycopg.errors.CheckViolation, match="running attempt"):
        sql(dsn, forged.format(spec="spec_digest"))  # the attempt is no longer running
