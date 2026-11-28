"""STORY-0086/0087 (#198, #199): resilience with real Celery workers over RabbitMQ.

Runs only where a broker exists (CI sets FOUNDATION_BROKER_URL). The test process plays
the supervisor (dispatch, containment, recovery), the workers are real processes with
fault-injecting handlers (`resilience_worker.py`). Every test ends with `reconcile`
passing: the cross-row invariants hold whatever was broken.
"""

import importlib.util
import os
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from conftest import ACTOR, PROJECT, key, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_invariants,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.publisher import CeleryPublisher
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, RetryPolicy, UnitSpec

BROKER = os.environ.get("FOUNDATION_BROKER_URL")
pytestmark = pytest.mark.skipif(not BROKER, reason="needs RabbitMQ (FOUNDATION_BROKER_URL)")
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
LEASE, CONTAIN_AFTER = 3, 1
TERMINAL = {"succeeded", "partial", "failed", "cancelled"}

spec = importlib.util.spec_from_file_location(
    "epic015_integration",
    ROOT / "tests/job/runner-direto-e-celery-rabbitmq-sobre-o-mesmo-nucleo/test_integration.py",
)
epic015 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(epic015)
broker, wait_for = epic015.broker, epic015.wait_for


class Workers(epic015.Workers):
    """Real worker processes running `resilience_worker.py`."""

    def start(self, name, concurrency=1, extra_env=None):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src/backend"), **(extra_env or {})}
        argv = [sys.executable, str(Path(__file__).with_name("resilience_worker.py"))]
        argv += [self.dsn, BROKER, name, str(self.logs), str(LEASE), str(concurrency)]
        self.processes[name] = subprocess.Popen(argv, env=env, start_new_session=True)
        wait_for(lambda: (self.logs / f"{name}.ready").exists(), 60, f"{name} ready")

    def runs(self, unit_id=None):
        return [line for line in self.started() if unit_id is None or line[0] == str(unit_id)]


@pytest.fixture
def workers(jobs_db, tmp_path):
    with psycopg.connect(jobs_db) as connection:
        connection.execute("TRUNCATE identity.drains, identity.outbox CASCADE")
    pool = Workers(jobs_db, tmp_path)
    yield pool
    pool.stop()


def create(service, *kinds):
    """One worker-mode job whose units have the given handler kinds."""
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/unit/{i}", "standard") for i, kind in enumerate(kinds)
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, PROJECT, key("resilience"), plan_id, "worker")["id"]


class Supervisor:
    """What the `supervise` loop does, with a short containment timeout for the tests."""

    def __init__(self, dsn, app, topology):
        self.dsn = dsn
        self.dispatcher = build_dispatcher(dsn, CeleryPublisher(app, topology))
        uow = PostgresJobsUnitOfWork(dsn)
        self.engine = Engine(uow, "supervisor", RetryPolicy(), LEASE, CONTAIN_AFTER)

    def tick(self):
        self.dispatcher.run_once()
        self.engine.contain()
        self.engine.recover(redeliver_after=2 * LEASE)

    def settle(self, job_ids, seconds=120):
        def done():
            self.tick()
            states = jobs_states(self.dsn, job_ids)
            return len(states) == len(job_ids) and set(states) <= TERMINAL

        wait_for(done, seconds, "jobs to settle")


def jobs_states(dsn, job_ids):
    return [s for (s,) in sql(dsn, "SELECT state FROM jobs.jobs WHERE id = ANY(%s)", (job_ids,))]


def units(dsn, job_id):
    return sql(
        dsn,
        "SELECT id, state, attempts, failure_code, result_ref FROM jobs.work_units "
        "WHERE job_id = %s ORDER BY position",
        (job_id,),
    )


def attempts(dsn, unit_id):
    return sql(
        dsn,
        "SELECT state, failure_code FROM jobs.attempts WHERE work_unit_id = %s ORDER BY number",
        (unit_id,),
    )


def reconciled(dsn):
    report = build_invariants(dsn).run()
    assert report["ok"], report


@pytest.fixture
def supervisor(service, broker):
    app, topology = broker
    return Supervisor(service[2], app, topology)


def test_epic_016_resiliencia_stuck_handler_is_contained(service, supervisor, workers):
    jobs, _plans, dsn = service
    workers.start("w1")
    job_id = create(service, "test.stuck")
    wait_for(lambda: supervisor.tick() or workers.runs(), 30, "the stuck unit to start")
    jobs.request_cancel(ACTOR, job_id, key("cancel"))
    supervisor.settle([job_id], seconds=30)
    ((unit_id, state, _n, _code, result),) = units(dsn, job_id)
    assert (state, result) == ("cancelled", None)
    assert attempts(dsn, unit_id) == [("cancelled", "cancel_timeout")]
    assert jobs.get(job_id)["state"] == "cancelled"
    # The handler wakes up and tries to publish: fenced off, and the worker keeps going.
    after = create(service, "test.ok")
    supervisor.settle([after], seconds=60)
    assert jobs.get(after)["state"] == "succeeded"
    assert units(dsn, job_id)[0][4] is None
    reconciled(dsn)


def test_epic_016_resiliencia_worker_crash_during_backoff(service, supervisor, workers):
    _jobs, _plans, dsn = service
    workers.start("doomed")
    job_id = create(service, "test.flaky")

    def backing_off():
        supervisor.tick()
        return units(dsn, job_id)[0][1:3] == ("pending", 1)

    wait_for(backing_off, 30, "the transient failure")
    workers.kill("doomed")  # dies while the unit waits for its backoff
    workers.start("survivor")
    supervisor.settle([job_id])
    ((unit_id, state, count, _code, result),) = units(dsn, job_id)
    assert (state, count, result) == ("succeeded", 2, f"artifacts://{unit_id}")
    assert attempts(dsn, unit_id) == [("failed", "handler_crashed"), ("succeeded", None)]
    gap = sql(
        dsn,
        "SELECT b.started_at - a.finished_at FROM jobs.attempts a JOIN jobs.attempts b "
        "ON b.work_unit_id = a.work_unit_id AND b.number = 2 WHERE a.number = 1 "
        "AND a.work_unit_id = %s",
        (unit_id,),
    )[0][0]
    assert gap >= timedelta(seconds=4)  # 5 s backoff with -20 % jitter at most
    reconciled(dsn)


def test_epic_016_resiliencia_redelivery_after_cancel(service, supervisor, workers):
    jobs, _plans, dsn = service
    job_id = create(service, "test.ok", "test.ok")
    supervisor.dispatcher.run_once()  # both TaskReady messages wait in the queue
    assert sql(
        dsn,
        "SELECT count(*) FROM jobs.outbox WHERE kind = 'TaskReady' AND published_at IS NOT NULL",
    ) == [(2,)]
    jobs.request_cancel(ACTOR, job_id, key("cancel"))
    workers.start("late")
    # Deliver whatever is queued; a cancelled unit is never claimed.
    wait_for(lambda: jobs.get(job_id)["state"] == "cancelled", 30, "the cancellation")
    time.sleep(2)
    assert workers.runs() == []
    assert [u[1:] for u in units(dsn, job_id)] == [("cancelled", 0, None, None)] * 2
    reconciled(dsn)


def test_epic_016_resiliencia_checkpoint_after_crash(service, supervisor, workers):
    _jobs, _plans, dsn = service
    workers.start("w1")
    job_id = create(service, "test.checkpoint")
    supervisor.settle([job_id])
    ((unit_id, state, count, _code, result),) = units(dsn, job_id)
    assert (state, count, result) == ("succeeded", 2, f"artifacts://{unit_id}")
    assert attempts(dsn, unit_id) == [("expired", "lease_expired"), ("succeeded", None)]
    notes = [line[3] for line in workers.runs(unit_id)]
    assert notes == ["-", f"checkpoints://{unit_id}/half"]  # the retry resumed
    reconciled(dsn)


def test_epic_016_resiliencia_resume_partial(service, supervisor, workers):
    jobs, _plans, dsn = service
    workers.start("w1", concurrency=2)
    job_id = create(service, "test.ok", "test.permanent")
    supervisor.settle([job_id])
    assert jobs.get(job_id)["state"] == "partial"
    (done_id, *_), (failed_id, *_) = units(dsn, job_id)
    assert units(dsn, job_id)[1][1:4] == ("failed", 1, "bad_input")
    jobs.resume(ACTOR, job_id, key("resume"))
    supervisor.settle([job_id])
    assert jobs.get(job_id)["state"] == "succeeded"
    assert [u[1:] for u in units(dsn, job_id)] == [
        ("succeeded", 1, None, f"artifacts://{done_id}"),
        ("succeeded", 2, None, f"artifacts://{failed_id}"),
    ]
    assert len(workers.runs(done_id)) == 1  # the finished unit was not run again
    reconciled(dsn)


def test_epic_016_resiliencia_load_with_transient_failures(service, supervisor, workers):
    """40 units, each failing once, over two workers with two children each."""
    _jobs, _plans, dsn = service
    workers.start("w1", concurrency=2)
    workers.start("w2", concurrency=2)
    job_ids = [create(service, *["test.flaky"] * 4) for _ in range(10)]
    supervisor.settle(job_ids, seconds=240)
    assert set(jobs_states(dsn, job_ids)) == {"succeeded"}
    per_unit = sql(
        dsn,
        "SELECT array_agg(a.state ORDER BY a.number) FROM jobs.attempts a "
        "JOIN jobs.work_units u ON u.id = a.work_unit_id WHERE u.job_id = ANY(%s) "
        "GROUP BY a.work_unit_id",
        (job_ids,),
    )
    assert len(per_unit) == 40 and {tuple(s) for (s,) in per_unit} == {("failed", "succeeded")}
    assert len(workers.runs()) == 80  # every attempt ran exactly once, none duplicated
    reconciled(dsn)


def test_epic_016_validacao_happy_path(service, supervisor, workers):
    """Checkpoint, retry and result through a real worker: every unit publishes its result."""
    jobs, _plans, dsn = service
    workers.start("w1", concurrency=2)
    job_id = create(service, "test.ok", "test.checkpoint", "test.flaky")
    supervisor.settle([job_id])
    assert jobs.get(job_id)["state"] == "succeeded"
    rows = units(dsn, job_id)
    assert [(state, result) for _id, state, _n, _code, result in rows] == [
        ("succeeded", f"artifacts://{unit_id}") for unit_id, *_ in rows
    ]
    assert [n for _id, _state, n, _code, _result in rows] == [1, 2, 2]
    reconciled(dsn)


def test_epic_016_validacao_negative_paths(service, supervisor, workers):
    """Unknown kind, permanent failure and an untrusted result: nothing is published."""
    jobs, _plans, dsn = service
    workers.start("w1", concurrency=2)
    job_id = create(service, "test.unknown", "test.permanent", "test.invalid")
    supervisor.settle([job_id])
    assert jobs.get(job_id)["state"] == "failed"
    assert [u[1:] for u in units(dsn, job_id)] == [
        ("quarantined", 1, "unknown_kind", None),
        ("failed", 1, "bad_input", None),
        ("failed", 1, "invalid_result", None),
    ]
    assert sql(dsn, "SELECT count(*) FROM jobs.work_units WHERE result_ref IS NOT NULL") == [(0,)]
    reconciled(dsn)
