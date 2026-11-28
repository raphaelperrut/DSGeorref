"""STORY-0094 (#206): REST, SSE, runner direto e Celery on one core (REQ-FS1-009).

Jobs are created, cancelled and resumed through the REST, followed through SSE, and run
by the direct runner or by real Celery workers over RabbitMQ (the EPIC-016 fault
handlers in `resilience_worker.py`). The test process plays the supervisor. The CLI of
REQ-FS1-009 belongs to EPIC-020. Runs only where a broker exists (FOUNDATION_BROKER_URL).
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid

import psycopg
import pytest
from conftest import ROOT, key, shortened
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_invariants,
    build_worker,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging import commands
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
    quarantine_queue,
    task_queues,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.publisher import CeleryPublisher
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, RetryPolicy, UnitSpec
from test_sse import auth, events_only, parse, sse

BROKER = os.environ.get("FOUNDATION_BROKER_URL")
pytestmark = pytest.mark.skipif(not BROKER, reason="needs RabbitMQ (FOUNDATION_BROKER_URL)")
HARNESS = ROOT / "tests/job/retries-redelivery-cancelamento-retomada-e-idempotencia"
LEASE, CONTAIN_AFTER = 3, 1
# Long enough to follow a job with retries to its end in one stream.
FOLLOW = {"poll_interval_seconds": 0.1, "heartbeat_seconds": 1, "max_duration_seconds": 60}


class Workers:
    def __init__(self, dsn, logs):
        self.dsn, self.logs, self.processes = dsn, logs, []

    def start(self, name, concurrency=2):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src/backend")}
        argv = [sys.executable, str(HARNESS / "resilience_worker.py"), self.dsn, BROKER, name]
        argv += [str(self.logs), str(LEASE), str(concurrency)]
        self.processes.append(subprocess.Popen(argv, env=env, start_new_session=True))
        deadline = time.monotonic() + 60
        while not (self.logs / f"{name}.ready").exists():
            assert time.monotonic() < deadline, f"{name} never became ready"
            time.sleep(0.2)

    def stop(self):
        for process in self.processes:
            os.killpg(process.pid, signal.SIGTERM)
        for process in self.processes:
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)


class Supervisor(threading.Thread):
    """Dispatch, containment and recovery, as the `supervise` loop does, in the background."""

    def __init__(self, dsn, app, topology):
        super().__init__(daemon=True)
        self.dispatcher = build_dispatcher(dsn, CeleryPublisher(app, topology))
        uow = PostgresJobsUnitOfWork(dsn)
        self.engine = Engine(uow, "supervisor", RetryPolicy(), LEASE, CONTAIN_AFTER)
        self.done = threading.Event()

    def run(self):
        while not self.done.is_set():
            self.dispatcher.run_once()
            self.engine.contain()
            self.engine.recover(redeliver_after=2 * LEASE)
            time.sleep(0.2)


@pytest.fixture
def stack(api, monkeypatch, tmp_path):
    """REST and SSE (long follow profile), RabbitMQ queues purged, workers and supervisor."""
    rest = shortened(api, monkeypatch, tmp_path, FOLLOW)
    topology = Topology.load()
    app = build_celery(BROKER, topology)
    declare(app, topology)
    with app.connection_for_write() as connection:
        for queue in (*task_queues(topology), quarantine_queue(topology)):
            queue(connection.default_channel).purge()
    workers, supervisor = Workers(api.env.dsn, tmp_path), Supervisor(api.env.dsn, app, topology)
    workers.start("w1")
    supervisor.start()
    yield rest, workers
    supervisor.done.set()
    supervisor.join(timeout=10)
    workers.stop()


def create(rest, project, *kinds, mode="worker"):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(k, f"plan://{plan_id}/unit/{i}", "standard") for i, k in enumerate(kinds)
    )
    rest.plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    response = rest.http.post(
        f"/api/v1/projects/{project}/jobs",
        json={"planId": str(plan_id), "executionMode": mode},
        headers=rest.headers("editor", key()),
    )
    assert response.status_code == 201, response.body
    return response.json()["data"]["jobId"]


def follow(rest, job, *, last=None, stop=None, budget=60):
    headers = auth(rest, "editor") + ([("Last-Event-ID", last)] if last else [])
    status, _h, body = asyncio.run(
        sse(rest.http.app, f"/api/v1/jobs/{job}/events", headers, stop=stop, budget=budget)
    )
    assert status == 200
    return [json.loads(f["data"]) for f in events_only(parse(body))]


def command(rest, job, name):
    return rest.http.post(f"/api/v1/jobs/{job}/{name}", headers=rest.headers("editor", key()))


def read(rest, job):
    return rest.http.get(f"/api/v1/jobs/{job}", headers=rest.headers("editor")).json()["data"]


def units(rest, job):
    return rest.env.sql(
        "SELECT state, failure_code, result_ref IS NOT NULL FROM jobs.work_units "
        "WHERE job_id = %s ORDER BY position",
        (job,),
    )


def same_as_polling(rest, job, streamed):
    polled = rest.http.get(
        f"/api/v1/jobs/{job}/events?limit=200", headers=rest.headers("editor")
    ).json()["items"]
    assert streamed == polled
    assert [e["sequence"] for e in polled] == list(range(1, len(polled) + 1))


def reconciled(rest):
    report = build_invariants(rest.env.dsn).run()
    assert report["ok"], report


def test_epic_017_validacao_happy_path(stack):
    """Celery and the direct runner, each followed by SSE from creation to success."""
    rest, _workers = stack
    project = rest.project(editor="editor")
    celery_job = create(rest, project, "test.ok", "test.checkpoint", "test.flaky")
    streamed = follow(rest, celery_job)  # ends by itself at the terminal state
    assert streamed[0]["type"] == "JobCreated" and streamed[-1]["payload"]["to"] == "succeeded"
    same_as_polling(rest, celery_job, streamed)
    assert units(rest, celery_job) == [("succeeded", None, True)] * 3
    assert read(rest, celery_job)["progress"] == 1

    direct_job = create(rest, project, "test.ok", "test.ok", mode="direct")
    worker = build_worker(
        rest.env.dsn,
        "direct",
        {"test.ok": lambda envelope, context: f"artifacts://{envelope['work_unit_id']}"},
        commands.drain_reports(rest.env.dsn),
    )

    class Flag:  # what commands.direct checks between units (its SIGTERM flag)
        requested = False

    stop = Flag()
    runner = threading.Thread(target=lambda: commands.direct(worker, stop, idle_seconds=0.1))
    runner.start()
    try:
        streamed = follow(rest, direct_job)
    finally:
        stop.requested = True
        runner.join(timeout=10)
    assert streamed[-1]["payload"]["to"] == "succeeded"
    same_as_polling(rest, direct_job, streamed)
    assert units(rest, direct_job) == [("succeeded", None, True)] * 2
    reconciled(rest)


def test_epic_017_validacao_negative_paths(stack):
    """Cancel through the REST is contained, a failed job is resumed through the REST,
    and commands the state does not allow answer 409."""
    rest, _workers = stack
    project = rest.project(editor="editor")

    stuck = create(rest, project, "test.stuck")
    running = follow(
        rest,
        stuck,
        stop=lambda frames: any('"to":"running"' in f.get("data", "") for f in frames),
    )
    answer = command(rest, stuck, "cancel")
    assert answer.status_code == 202 and answer.json()["data"]["state"] == "accepted"
    assert command(rest, stuck, "resume").status_code == 409  # not failed or partial
    rest_of_it = follow(rest, stuck, last=str(running[-1]["sequence"]))
    assert rest_of_it[-1]["payload"]["to"] == "cancelled"
    same_as_polling(rest, stuck, running + rest_of_it)
    assert units(rest, stuck) == [("cancelled", None, False)]
    with psycopg.connect(rest.env.dsn) as connection:
        attempt = connection.execute(
            "SELECT a.state, a.failure_code FROM jobs.attempts a "
            "JOIN jobs.work_units u ON u.id = a.work_unit_id WHERE u.job_id = %s",
            (stuck,),
        ).fetchall()
    assert attempt == [("cancelled", "cancel_timeout")]
    assert command(rest, stuck, "cancel").status_code == 409  # already terminal

    failing = create(rest, project, "test.permanent", "test.unknown")
    first = follow(rest, failing)
    assert first[-1]["payload"]["to"] == "failed"
    assert units(rest, failing) == [
        ("failed", "bad_input", False),
        ("quarantined", "unknown_kind", False),
    ]
    answer = command(rest, failing, "resume")
    assert answer.status_code == 202 and answer.json()["data"]["state"] == "accepted"
    second = follow(rest, failing, last=str(first[-1]["sequence"]))
    moves = [event["payload"]["to"] for event in second if event["type"] == "JobStateChanged"]
    assert moves[0] == "queued" and moves[-1] == "partial"
    # The resumed image runs again before the job is queued (EPIC-018).
    assert second[0]["type"] == "ItemStateChanged" and second[0]["payload"]["to"] == "running"
    same_as_polling(rest, failing, first + second)
    # The permanent failure ran again and succeeded; the poison unit stays quarantined.
    assert units(rest, failing) == [
        ("succeeded", None, True),
        ("quarantined", "unknown_kind", False),
    ]
    reconciled(rest)
