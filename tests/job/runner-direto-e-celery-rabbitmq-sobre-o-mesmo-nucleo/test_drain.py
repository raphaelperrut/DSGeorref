"""STORY-0078 (#190): drain reconciliation against the BC-002 authority (REQ-WORKER-010)."""

import uuid
from datetime import UTC, datetime, timedelta
from importlib import import_module

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_reconciler,
    build_worker,
)

ADMIN = (
    "dsgeorref.contexts.identity_access.adapters."
    "limites-idempotencia-audit-log-e-controles-administrat.runtime"
)
ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()
# Shape-valid placeholder; this account never signs in.
ARGON = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$aGFzaGhhc2g"


def accepted_drain(dsn, deadline_seconds=600):
    """An operation as STORY-0052 accepts it; BC-010 never creates one."""
    account, drain, now = uuid.uuid4(), uuid.uuid4(), datetime.now(UTC)
    with psycopg.connect(dsn) as connection:
        connection.execute("TRUNCATE identity.drains, identity.outbox CASCADE")
        connection.execute(
            "INSERT INTO identity.accounts (id, username, password_hash, recovery_hash, state,"
            " revision, administrator) VALUES (%s, %s, %s, %s, 'active', 1, false)",
            (account, f"admin-{account.hex[:8]}", ARGON, "0" * 64),
        )
        connection.execute(
            "INSERT INTO identity.drains VALUES (%s, %s, 'accepted', 1, %s, %s, %s, '1.2.0', %s)",
            (drain, account, now + timedelta(seconds=deadline_seconds), now, now, uuid.uuid4()),
        )
    return drain


def drain_state(dsn, drain):
    with psycopg.connect(dsn) as connection:
        state = connection.execute(
            "SELECT state FROM identity.drains WHERE id = %s", (drain,)
        ).fetchone()[0]
        kinds = connection.execute(
            "SELECT kind FROM identity.outbox WHERE aggregate_id = %s ORDER BY created_at",
            (drain,),
        ).fetchall()
        audit = connection.execute(
            "SELECT action FROM identity.observations WHERE target_id = %s ORDER BY observed_at",
            (drain,),
        ).fetchall()
    return state, [k for (k,) in kinds], [a for (a,) in audit]


@pytest.fixture
def reports(jobs_db):
    with psycopg.connect(jobs_db) as connection:
        connection.execute("TRUNCATE identity.drains, identity.outbox CASCADE")
    return import_module(ADMIN).build_drain_reports(jobs_db)


def test_req_worker_010_drain_waits_for_running_units(service, reports):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, f"drain-{uuid.uuid4().hex}", plans.add(PROJECT, 2), "direct")
    engine = build_engine(dsn, "busy")
    running = engine.acquire()  # admitted before the drain
    drain = accepted_drain(dsn)
    reconciler = build_reconciler(dsn, reports)
    worker = build_worker(dsn, "late", {"classic.match": lambda e, c: None}, reports)

    assert worker.poll() is False  # accepted already closes admission
    assert reconciler.reconcile() == "draining"
    assert reconciler.reconcile() == "draining"  # unit still running
    assert worker.poll() is False
    engine.succeed(running)
    assert reconciler.reconcile() == "drained"
    assert reconciler.reconcile() is None  # nothing active any more
    assert drain_state(dsn, drain) == (
        "drained",
        ["DrainState.draining", "DrainState.drained"],
        ["drain_draining", "drain_drained"],
    )
    # The other unit never started during the drain and runs once admission reopens.
    assert worker.poll() is True


def test_drain_fails_when_the_deadline_passes_first(service, reports):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, f"late-{uuid.uuid4().hex}", plans.add(PROJECT, 1), "direct")
    engine = build_engine(dsn, "busy")
    running = engine.acquire()
    drain = accepted_drain(dsn, deadline_seconds=0)
    assert build_reconciler(dsn, reports).reconcile() == "failed"
    assert drain_state(dsn, drain)[0] == "failed"
    engine.succeed(running)  # the unit itself is not interrupted


def test_reports_only_read_and_move_the_bc002_drain(jobs_db, reports):
    assert reports.active() is None
    drain = accepted_drain(jobs_db)
    assert reports.active()["operationId"] == str(drain)
    assert reports.transition(drain, "draining")["state"] == "draining"
    assert reports.transition(drain, "draining")["state"] == "draining"  # redelivery
    with pytest.raises(Exception, match="precondition_failed"):
        reports.transition(drain, "accepted")


def test_unsupported_policy_fails_closed(tmp_path, jobs_db):
    policy = tmp_path / "policy.json"
    policy.write_text('{"version": "9.9.9"}', encoding="utf-8")
    with pytest.raises(Exception, match="internal_error"):
        import_module(ADMIN).build_drain_reports(jobs_db, policy)
