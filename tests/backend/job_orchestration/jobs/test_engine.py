"""STORY-0070/0071 (#182, #183): leases, fencing, retry, dispatch and safe points.

REQ-WORKER-005/006/007/009 on a real PostgreSQL.
"""

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_engine,
)
from dsgeorref.contexts.job_orchestration.application.jobs.runner import (
    Runner,
    TaskFailure,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, RetryPolicy
from jsonschema import Draft202012Validator

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
ENVELOPE = json.loads((ROOT / "contracts/events/task-envelope.schema.json").read_text("utf-8"))
ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def lost(call, *args):
    with pytest.raises(JobError) as error:
        call(*args)
    assert error.value.code == "lease_lost"


def expire(dsn, unit_id):
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE id = %s",
        (unit_id,),
    )


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )
    sql(dsn, "ALTER TABLE jobs.outbox DISABLE TRIGGER guard_outbox")
    try:
        sql(dsn, "UPDATE jobs.outbox SET available_at = now() WHERE published_at IS NULL")
    finally:
        sql(dsn, "ALTER TABLE jobs.outbox ENABLE TRIGGER guard_outbox")


def test_req_worker_005_fencing_blocks_late_effects(service, jobs_db):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("fence"), plans.add(PROJECT, units=1), "direct")
    a, b = build_engine(dsn, "worker-a"), build_engine(dsn, "worker-b")
    first = a.acquire()
    assert first.token == 1 and b.acquire() is None
    expire(dsn, first.unit_id)
    assert a.recover() == {"expired": 1, "reoffered": 0, "released": 0}
    ready_now(dsn)
    second = b.acquire()
    assert second.token == 2 and second.owner == "worker-b"
    # Worker A lost its lease: nothing it does now is committed.
    events_before = len(jobs.events(job["id"], 0, 200))
    for call in (a.heartbeat, a.succeed, a.stop):
        lost(call, first)
    lost(a.fail, first, "transient", "stage_timeout")
    assert len(jobs.events(job["id"], 0, 200)) == events_before
    assert b.succeed(second)["state"] == "succeeded"
    attempts = sql(
        dsn, "SELECT number, fencing_token, state, owner FROM jobs.attempts ORDER BY number"
    )
    assert attempts == [(1, 1, "expired", "worker-a"), (2, 2, "succeeded", "worker-b")]


def test_req_worker_006_retry_taxonomy_and_quarantine(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("retry"), plans.add(PROJECT, units=1), "direct")
    delays = []
    for _ in range(2):
        lease = engine.acquire()
        engine.fail(lease, "transient", "stage_timeout")
        (row,) = sql(dsn, "SELECT extract(epoch FROM not_before - updated_at) FROM jobs.work_units")
        delays.append(round(float(row[0])))
        assert engine.acquire() is None  # backoff not reached yet
        ready_now(dsn)
    # 5 s and 10 s with the contract jitter of +-20 % (REQ-EPIC-016).
    assert 4 <= delays[0] <= 6 and 8 <= delays[1] <= 12
    job = engine.fail(engine.acquire(), "transient", "stage_timeout")
    assert job["state"] == "failed"
    assert sql(dsn, "SELECT state, attempts, failure_code FROM jobs.work_units") == [
        ("failed", 3, "stage_timeout")
    ]
    poison = jobs.create(ACTOR, PROJECT, key("poison"), plans.add(PROJECT, units=1), "direct")
    assert engine.fail(engine.acquire(), "poison", "undecodable")["state"] == "failed"
    states = sql(dsn, "SELECT state FROM jobs.work_units WHERE job_id = %s", (poison["id"],))
    assert states == [("quarantined",)]
    with pytest.raises(JobError):
        RetryPolicy().decide("mystery", 1)
    middle = RetryPolicy(uniform=lambda: 0.5)  # jitter factor exactly 1
    assert middle.decide("transient", 1) == ("pending", 5)
    assert middle.decide("transient", 3) == ("failed", 0)
    assert RetryPolicy(backoff_cap=7, uniform=lambda: 0.5).decide("lease_expired", 2) == (
        "pending",
        7,
    )


def test_req_worker_007_outbox_dispatch_and_claim(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("dispatch"), plans.add(PROJECT, units=2), "worker")
    published = []
    dispatcher = build_dispatcher(dsn, lambda kind, payload: published.append((kind, payload)))
    assert dispatcher.run_once() == 3  # JobCreated + two TaskReady
    tasks = [payload for kind, payload in published if kind == "TaskReady"]
    assert len(tasks) == 2
    for envelope in tasks:
        Draft202012Validator(ENVELOPE).validate(envelope)
    # Direct polling never takes worker-mode units; the worker claims what it received.
    assert engine.acquire() is None
    lease = engine.claim(tasks[0])
    assert lease is not None and lease.attempt_id == uuid.UUID(tasks[0]["attempt_id"])
    assert engine.claim(tasks[0]) is None  # duplicate delivery
    engine.succeed(lease)
    assert engine.claim(tasks[0]) is None  # late delivery after completion
    # A transient failure re-offers the unit, but not before its backoff.
    engine.fail(engine.claim(tasks[1]), "transient", "stage_timeout")
    published.clear()
    dispatcher.run_once()
    assert [kind for kind, _ in published] == ["JobEvent"] * len(published)
    ready_now(dsn)
    dispatcher.run_once()
    retry = [payload for kind, payload in published if kind == "TaskReady"]
    assert len(retry) == 1 and retry[0]["attempt_id"] != tasks[1]["attempt_id"]
    assert engine.succeed(engine.claim(retry[0]))["state"] == "succeeded"
    assert jobs.get(job["id"])["state"] == "succeeded"


def test_dispatch_failure_keeps_the_row_for_redelivery(service):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("broken-transport"), plans.add(PROJECT, units=1), "worker")

    def broken(kind, payload):
        raise ConnectionError("broker down")

    with pytest.raises(ConnectionError):
        build_dispatcher(dsn, broken).run_once()
    assert sql(dsn, "SELECT count(*) FROM jobs.outbox WHERE published_at IS NULL") == [(2,)]
    sent = []
    assert build_dispatcher(dsn, lambda k, p: sent.append(k)).run_once() == 2


def test_unclaimed_offers_are_redelivered(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("lost-message"), plans.add(PROJECT, units=1), "worker")
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '10 minutes', "
        "revision = revision + 1",
    )
    assert engine.recover() == {"expired": 0, "reoffered": 1, "released": 0}
    offers = sql(dsn, "SELECT payload->>'attempt_id' FROM jobs.outbox WHERE kind = 'TaskReady'")
    assert len({row[0] for row in offers}) == 2


def test_req_worker_009_cancel_at_safe_point_never_retries(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("cancel-retry"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    # A transient failure after the request ends the unit instead of retrying it.
    assert engine.fail(lease, "transient", "stage_timeout")["state"] == "cancelled"
    assert sql(dsn, "SELECT state FROM jobs.work_units") == [("cancelled",)]


def test_concurrent_workers_run_each_unit_once(service, jobs_db):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("swarm"), plans.add(PROJECT, units=12), "direct")
    seen, lock = [], threading.Lock()

    def worker(name):
        engine = build_engine(dsn, name)
        while (lease := engine.acquire()) is not None:
            with lock:
                seen.append(lease.unit_id)
            engine.succeed(lease)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(worker, [f"w{i}" for i in range(6)]))
    assert len(seen) == len(set(seen)) == 12
    assert jobs.get(job["id"])["state"] == "succeeded"
    events = jobs.events(job["id"], 0, 200)
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
    assert sql(dsn, "SELECT max(attempts) FROM jobs.work_units") == [(1,)]


def test_runner_outcomes(service, engine):
    jobs, plans, dsn = service
    calls = []

    def ok(envelope, checkpoint):
        checkpoint()
        calls.append(envelope["work_unit_id"])

    def bad(envelope, checkpoint):
        raise TaskFailure("permanent", "invalid_scene")

    def crash(envelope, checkpoint):
        raise RuntimeError("segfault-like")

    runner = Runner(engine, {"classic.match": ok})
    jobs.create(ACTOR, PROJECT, key("ok"), plans.add(PROJECT, units=2), "direct")
    while runner.run_once():
        pass
    assert len(calls) == 2 and runner.run_once() is False

    failing = Runner(engine, {"classic.match": bad})
    job = jobs.create(ACTOR, PROJECT, key("bad"), plans.add(PROJECT, units=1), "direct")
    failing.run_once()
    assert jobs.get(job["id"])["state"] == "failed"

    crashing = Runner(engine, {"classic.match": crash})
    job = jobs.create(ACTOR, PROJECT, key("crash"), plans.add(PROJECT, units=1), "direct")
    crashing.run_once()
    unit = jobs.units(job["id"])[0]
    assert (unit["state"], unit["failure_code"]) == ("pending", None)

    unknown = Runner(engine, {})
    ready_now(dsn)
    unknown.run_once()
    assert jobs.units(job["id"])[0]["state"] == "quarantined"


def test_runner_stops_at_checkpoint_when_cancelled(service, engine):
    jobs, plans, _dsn = service
    job = jobs.create(ACTOR, PROJECT, key("stop"), plans.add(PROJECT, units=1), "direct")

    def long_task(envelope, checkpoint):
        jobs.request_cancel(ACTOR, job["id"], key("cancel-now"))
        checkpoint()
        raise AssertionError("work continued after cancellation")

    Runner(engine, {"classic.match": long_task}).run_once()
    assert jobs.get(job["id"])["state"] == "cancelled"


@pytest.mark.parametrize(
    "statement",
    (
        "UPDATE jobs.work_units SET lease_token = 0, revision = revision + 1",
        "UPDATE jobs.work_units SET lease_owner = NULL, revision = revision + 1",
        "UPDATE jobs.attempts SET state = 'failed', finished_at = now()",
        "DELETE FROM jobs.attempts",
    ),
)
def test_schema_guards_leases(service, engine, statement):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("guard"), plans.add(PROJECT, units=1), "direct")
    engine.succeed(engine.acquire())  # attempt finished; unit no longer running
    jobs.create(ACTOR, PROJECT, key("guard-2"), plans.add(PROJECT, units=1), "direct")
    engine.acquire()  # one running attempt with a lease
    with psycopg.connect(dsn) as connection, pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(statement)
