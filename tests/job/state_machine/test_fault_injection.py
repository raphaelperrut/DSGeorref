"""STORY-0072/0073 (#184, #185): fault injection on a real PostgreSQL (REQ-EPIC-014).

Each scenario breaks one thing (a process, a transaction, the transport, a lock or
the clock) and checks the authoritative state afterwards.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs import postgres
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_engine,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def runnable_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def invariants(dsn):
    """What must hold whatever was broken: one open attempt per running unit, gapless events."""
    assert sql(
        dsn,
        "SELECT count(*) FROM jobs.work_units u WHERE u.state = 'running' AND "
        "(SELECT count(*) FROM jobs.attempts a WHERE a.work_unit_id = u.id "
        "AND a.state = 'running') <> 1",
    ) == [(0,)]
    assert sql(
        dsn,
        "SELECT count(*) FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id "
        "WHERE a.state = 'running' AND u.state <> 'running'",
    ) == [(0,)]
    assert sql(
        dsn,
        "SELECT count(*) FROM (SELECT job_id, max(sequence) m, count(*) c "
        "FROM jobs.job_events GROUP BY job_id) s WHERE m <> c",
    ) == [(0,)]
    assert sql(
        dsn,
        "SELECT count(*) FROM jobs.job_events e WHERE NOT EXISTS (SELECT 1 FROM jobs.outbox o "
        "WHERE o.kind = 'JobEvent' AND (o.payload->>'event_id')::uuid = e.id)",
    ) == [(0,)]


def test_killed_worker_process_is_recovered(service):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("kill"), plans.add(PROJECT, units=1), "direct")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src/backend")}
    worker = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("crash_worker.py")), dsn],
        stdout=subprocess.PIPE,
        env=env,
        text=True,
    )
    try:
        held = json.loads(worker.stdout.readline())
        worker.send_signal(signal.SIGKILL)
        worker.wait(timeout=10)
    finally:
        if worker.poll() is None:
            worker.kill()
    assert held["token"] == 1
    survivor = build_engine(dsn, "survivor")
    assert survivor.acquire() is None  # the dead worker's lease is still valid
    time.sleep(2.2)
    assert survivor.recover()["expired"] == 1
    runnable_now(dsn)
    lease = survivor.acquire()
    assert (str(lease.unit_id), lease.token) == (held["unit"], 2)
    assert survivor.succeed(lease)["state"] == "succeeded"
    assert sql(dsn, "SELECT state, owner FROM jobs.attempts ORDER BY number") == [
        ("expired", "doomed-worker"),
        ("succeeded", "survivor"),
    ]
    invariants(dsn)
    assert jobs.get(job["id"])["state"] == "succeeded"


def test_crash_inside_the_transaction_leaves_no_partial_state(service, engine, monkeypatch):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("atomic"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    before = sql(dsn, "SELECT count(*) FROM jobs.job_events")
    original = postgres.PostgresJobStore.insert

    def crash_on_event(self, table, record):
        if table == "job_events":
            raise RuntimeError("process died after the unit update")
        return original(self, table, record)

    monkeypatch.setattr(postgres.PostgresJobStore, "insert", crash_on_event)
    with pytest.raises(RuntimeError):
        engine.succeed(lease)
    monkeypatch.setattr(postgres.PostgresJobStore, "insert", original)
    # The unit update was rolled back with the failed transaction.
    assert sql(dsn, "SELECT state FROM jobs.work_units") == [("running",)]
    assert sql(dsn, "SELECT count(*) FROM jobs.job_events") == before
    assert engine.succeed(lease)["state"] == "succeeded"
    invariants(dsn)
    assert jobs.get(job["id"])["state"] == "succeeded"


def test_lost_publish_acknowledgement_redelivers_and_is_deduplicated(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("ack"), plans.add(PROJECT, units=1), "worker")
    delivered = []

    def deliver_then_die(kind, payload):
        delivered.append((kind, payload))
        if kind == "TaskReady":
            raise ConnectionError("acknowledgement lost after delivery")

    with pytest.raises(ConnectionError):
        build_dispatcher(dsn, deliver_then_die).run_once()
    build_dispatcher(dsn, lambda kind, payload: delivered.append((kind, payload))).run_once()
    tasks = [payload for kind, payload in delivered if kind == "TaskReady"]
    assert len(tasks) == 2 and tasks[0] == tasks[1]  # the same envelope, twice
    lease = engine.claim(tasks[0])
    assert lease is not None and engine.claim(tasks[1]) is None
    engine.succeed(lease)
    invariants(dsn)


def test_lock_contention_fails_cleanly_and_retries(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("lock"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    held, release = threading.Event(), threading.Event()

    def hold_job_lock():
        with psycopg.connect(dsn) as connection, connection.transaction():
            connection.execute("SELECT 1 FROM jobs.jobs WHERE id = %s FOR UPDATE", (job["id"],))
            held.set()
            release.wait(15)

    holder = threading.Thread(target=hold_job_lock)
    holder.start()
    held.wait(5)
    try:
        with pytest.raises(JobError) as error:
            engine.heartbeat(lease)  # waits for lock_timeout (5 s), then gives up
        assert error.value.code == "authority_unavailable"
    finally:
        release.set()
        holder.join()
    assert sql(dsn, "SELECT revision FROM jobs.work_units") == [(2,)]
    assert engine.heartbeat(lease) is False
    invariants(dsn)


def test_expired_lease_rejects_a_slow_worker_before_recovery(service):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("slow"), plans.add(PROJECT, units=1), "direct")
    slow = build_engine(dsn, "slow-worker", lease_seconds=1)
    lease = slow.acquire()
    time.sleep(1.2)
    for call in (slow.heartbeat, slow.succeed):
        with pytest.raises(JobError) as error:
            call(lease)
        assert error.value.code == "lease_lost"
    assert sql(dsn, "SELECT state FROM jobs.attempts") == [("running",)]
    assert slow.recover()["expired"] == 1
    invariants(dsn)


def test_poison_flood_is_quarantined_without_looping(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("poison"), plans.add(PROJECT, units=20), "direct")
    handled = 0
    while (lease := engine.acquire()) is not None:
        engine.fail(lease, "poison", "undecodable")
        handled += 1
    assert handled == 20
    assert jobs.get(job["id"])["state"] == "failed"
    assert sql(dsn, "SELECT state, count(*) FROM jobs.work_units GROUP BY state") == [
        ("quarantined", 20)
    ]
    invariants(dsn)
