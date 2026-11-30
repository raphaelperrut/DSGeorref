"""jobs_v3 upgrades populated v2 data in place and refuses to drop new state (ADR-026)."""

from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from conftest import ACTOR, PROJECT, key, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs import migration
from sqlalchemy import create_engine

# Rows of tables newer than v2; TRUNCATE skips their append-only triggers.
V3_ONLY = "jobs.checkpoint_decisions, jobs.checkpoints"


def alembic(dsn, action, target):
    engine = create_engine(dsn.replace("postgresql://", "postgresql+psycopg://", 1))
    try:
        with engine.begin() as connection:
            config = Config()
            config.set_main_option(
                "script_location", str(Path(migration.__file__).parent / "migrations")
            )
            config.attributes["connection"] = connection
            getattr(command, action)(config, target)
    finally:
        engine.dispose()


def test_v2_rows_are_backfilled(service, engine):
    jobs, plans, dsn = service
    with psycopg.connect(dsn) as connection:
        connection.execute(f"TRUNCATE {V3_ONLY}")
    alembic(dsn, "downgrade", "jobs_v2")
    try:
        # Rows written by v2 code: a job with a running unit, then cancelled.
        job = jobs_v2_job(dsn)
    finally:
        alembic(dsn, "upgrade", "head")
    units = sql(
        dsn,
        "SELECT spec_digest = jobs.unit_spec_digest(job_id, kind, payload_ref, resource_class), "
        "retry_base, result_ref FROM jobs.work_units WHERE job_id = %s",
        (job,),
    )
    assert units == [(True, 0, None)]
    assert sql(
        dsn,
        "SELECT a.spec_digest = u.spec_digest FROM jobs.attempts a "
        "JOIN jobs.work_units u ON u.id = a.work_unit_id WHERE a.job_id = %s",
        (job,),
    ) == [(True,)]
    assert sql(
        dsn, "SELECT cancel_requested_at = updated_at FROM jobs.jobs WHERE id = %s", (job,)
    ) == [(True,)]
    # Everything still works on the upgraded rows.
    fresh = jobs.create(ACTOR, PROJECT, key("after"), plans.add(PROJECT, units=1), "direct")
    engine.succeed(engine.acquire(), "artifacts://after")
    assert jobs.get(fresh["id"])["state"] == "succeeded"


def jobs_v2_job(dsn):
    """Insert v2-shaped rows directly; the v3 services cannot run on a v2 schema."""
    import uuid

    job, unit, attempt = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO jobs.jobs (id, project_id, plan_id, plan_version, execution_mode, state, "
            "cancel_requested, progress, revision, created_by, created_at, updated_at) "
            "VALUES (%s, %s, %s, '1.0.0', 'direct', 'running', false, 0, 1, %s, now(), now())",
            (job, PROJECT, uuid.uuid4(), ACTOR),
        )
        connection.execute(
            "INSERT INTO jobs.work_units (id, job_id, position, kind, payload_ref, "
            "resource_class, state, attempts, revision, created_at, updated_at, lease_owner, "
            "lease_token, lease_expires_at) VALUES (%s, %s, 0, 'classic.match', 'plan://p/0', "
            "'standard', 'running', 1, 1, now(), now(), 'w', 1, now() + interval '1 minute')",
            (unit, job),
        )
        connection.execute(
            "INSERT INTO jobs.attempts (id, work_unit_id, job_id, number, owner, fencing_token, "
            "state, started_at) VALUES (%s, %s, %s, 1, 'w', 1, 'running', now())",
            (attempt, unit, job),
        )
        connection.execute(
            "UPDATE jobs.jobs SET cancel_requested = true, state = 'cancelling', "
            "revision = revision + 1, updated_at = now() WHERE id = %s",
            (job,),
        )
    return job


def test_downgrade_refuses_to_lose_results_or_checkpoints(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("keep"), plans.add(PROJECT, units=1), "direct")
    engine.succeed(engine.acquire(), "artifacts://kept")
    with pytest.raises(Exception, match="checkpoints or results exist"):
        alembic(dsn, "downgrade", "jobs_v2")
    # The refused downgrade rolls back whole: the schema stays at head.
    assert sql(dsn, "SELECT version_num FROM jobs.alembic_version") == [("jobs_v14",)]


MANIFEST = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}
COLUMNS = (
    "SELECT column_name FROM information_schema.columns WHERE table_schema = 'jobs' "
    "AND table_name = 'checkpoints' AND column_name IN ('manifest', 'content_digest') "
    "ORDER BY column_name"
)


def test_v13_downgrade_refuses_to_lose_declared_manifests(service, engine):
    jobs, plans, dsn = service
    with psycopg.connect(dsn) as connection:
        connection.execute("TRUNCATE jobs.checkpoint_decisions")  # only v13 refuses here
    jobs.create(ACTOR, PROJECT, key("manifest"), plans.add(PROJECT, units=1), "direct")
    engine.save_checkpoint(engine.acquire(), MANIFEST, "checkpoints://kept", "c" * 64)
    with pytest.raises(Exception, match="checkpoints with a manifest exist"):
        alembic(dsn, "downgrade", "jobs_v12")
    assert sql(dsn, "SELECT version_num FROM jobs.alembic_version") == [("jobs_v14",)]
    assert sql(dsn, COLUMNS) == [("content_digest",), ("manifest",)]


def test_v13_round_trip_without_manifests(service):
    _jobs, _plans, dsn = service
    with psycopg.connect(dsn) as connection:
        connection.execute(f"TRUNCATE {V3_ONLY}")
    alembic(dsn, "downgrade", "jobs_v12")
    try:
        assert sql(dsn, COLUMNS) == []
    finally:
        alembic(dsn, "upgrade", "head")
    assert sql(dsn, COLUMNS) == [("content_digest",), ("manifest",)]


def test_v14_downgrade_refuses_to_lose_restore_evidence(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("evidence"), plans.add(PROJECT, units=1), "direct")
    assert engine.checkpoint(engine.acquire(), MANIFEST) is None  # records "none"
    with pytest.raises(Exception, match="checkpoint decisions exist"):
        alembic(dsn, "downgrade", "jobs_v13")
    assert sql(dsn, "SELECT version_num FROM jobs.alembic_version") == [("jobs_v14",)]
