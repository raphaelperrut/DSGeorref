"""STORY-0068: schema `jobs` refuses what the domain refuses (REQ-DBSCHEMA-008/009)."""

import uuid

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def job(service):
    jobs, plans, dsn = service
    row = jobs.create(ACTOR, PROJECT, f"schema-{uuid.uuid4().hex}", plans.add(PROJECT, units=1))
    return dsn, row


@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE jobs.jobs SET state = 'succeeded', revision = revision + 1",
        "UPDATE jobs.jobs SET revision = revision + 2",
        "UPDATE jobs.jobs SET plan_id = gen_random_uuid(), revision = revision + 1",
        "UPDATE jobs.jobs SET progress = 1, revision = revision + 1",
        "UPDATE jobs.work_units SET state = 'succeeded', revision = revision + 1",
        "UPDATE jobs.work_units SET attempts = -1, revision = revision + 1",
        "UPDATE jobs.job_events SET type = 'Forged'",
        "DELETE FROM jobs.job_events",
        "DELETE FROM jobs.outbox",
        "UPDATE jobs.outbox SET kind = 'Forged', published_at = now()",
        "DELETE FROM jobs.requests",
        "DELETE FROM jobs.job_transitions",
    ),
)
def test_database_refuses_invalid_changes(job, statement):
    dsn, _row = job
    with psycopg.connect(dsn) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(statement)


def test_event_sequence_is_gapless_and_outbox_publishes_once(job):
    dsn, row = job
    with psycopg.connect(dsn) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO jobs.job_events VALUES (gen_random_uuid(), %s, 5, 'Gap', '{}', now())",
            (row["id"],),
        )
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "UPDATE jobs.outbox SET published_at = now() WHERE aggregate_id = %s", (row["id"],)
        )
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                "UPDATE jobs.outbox SET published_at = now() WHERE aggregate_id = %s", (row["id"],)
            )


def test_cancellation_cannot_be_withdrawn(job):
    dsn, row = job
    with psycopg.connect(dsn) as connection:
        with pytest.raises(psycopg.errors.CheckViolation):  # the request time is mandatory
            connection.execute(
                "UPDATE jobs.jobs SET cancel_requested = true, revision = revision + 1 "
                "WHERE id = %s",
                (row["id"],),
            )
        connection.rollback()
        connection.execute(
            "UPDATE jobs.jobs SET cancel_requested = true, cancel_requested_at = now(), "
            "revision = revision + 1 WHERE id = %s",
            (row["id"],),
        )
        connection.commit()
        for change in (
            "cancel_requested = false, cancel_requested_at = NULL",
            "cancel_requested_at = now() + interval '1 hour'",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                connection.execute(
                    f"UPDATE jobs.jobs SET {change}, revision = revision + 1 WHERE id = %s",
                    (row["id"],),
                )
            connection.rollback()


def test_downgrade_refuses_to_drop_jobs_and_round_trips_when_empty(job):
    dsn, _row = job
    url = dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    with pytest.raises(Exception, match="jobs exist"):
        migrate(url, "downgrade")
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "TRUNCATE jobs.requests, jobs.outbox, jobs.job_events, jobs.scheduler_decisions, "
            "jobs.checkpoint_decisions, jobs.checkpoint_releases, jobs.checkpoints, jobs.items, "
            "jobs.attempts, jobs.work_units, jobs.jobs"
        )
    migrate(url, "downgrade")
    migrate(url, "upgrade")
    with psycopg.connect(dsn) as connection:
        assert connection.execute("SELECT version_num FROM jobs.alembic_version").fetchone() == (
            "jobs_v16",
        )
