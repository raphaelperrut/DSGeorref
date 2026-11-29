"""EPIC-020 Lote 3: the CLI end to end with real processes (REQ-FS1-009, decision 8).

The instance runs as the operator would run it: `python -m dsgeorref ops supervise` and a
Celery worker over RabbitMQ. Through the CLI alone the operator creates a project,
ingests a workspace file, creates a worker-mode job, follows it to its end and reads the
verdict of each image. With the test handlers the job succeeds; with the production
worker (`ops worker`, which knows no processing kind yet) every unit fails closed.

Runs only where a broker exists (CI sets FOUNDATION_BROKER_URL).
"""

import json
import os
import signal
import subprocess
import sys
import time
import uuid

import pytest
from conftest import ROOT, token
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
    quarantine_queue,
    task_queues,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec

BROKER = os.environ.get("FOUNDATION_BROKER_URL")
pytestmark = pytest.mark.skipif(not BROKER, reason="needs RabbitMQ (FOUNDATION_BROKER_URL)")
TEST_WORKER = ROOT / "tests/job/retries-redelivery-cancelamento-retomada-e-idempotencia"
TEST_WORKER = TEST_WORKER / "resilience_worker.py"
IMAGES = ("cena-1", "cena-2", "cena-3")


class Instance:
    """`ops supervise` and one worker, each in its own process group."""

    def __init__(self, api, tmp_path):
        self.api, self.logs, self.processes = api, tmp_path / "logs", []
        self.logs.mkdir()
        self.env = {
            **os.environ,
            "PYTHONPATH": str(ROOT / "src/backend"),
            "DSGEOREF_JOBS_DSN": api.env.dsn,
            "DSGEOREF_BROKER_URL": BROKER,
            "DSGEOREF_WORKSPACE_OBJECTS_DIR": str(api.env.objects_dir),
        }
        topology = Topology.load()
        app = build_celery(BROKER, topology)
        declare(app, topology)
        with app.connection_for_write() as connection:
            for queue in (*task_queues(topology), quarantine_queue(topology)):
                queue(connection.default_channel).purge()

    def start(self, *argv, log):
        handle = (self.logs / f"{log}.out").open("w")
        process = subprocess.Popen(
            [sys.executable, *argv],
            env=self.env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.processes.append(process)
        return process

    def supervise(self):
        return self.start("-m", "dsgeorref", "ops", "supervise", log="supervise")

    def production_worker(self):
        return self.start("-m", "dsgeorref", "ops", "worker", log="worker")

    def test_worker(self):
        self.start(
            str(TEST_WORKER),
            self.api.env.dsn,
            BROKER,
            "w1",
            str(self.logs),
            "30",
            "2",
            log="test-worker",
        )
        deadline = time.monotonic() + 60
        while not (self.logs / "w1.ready").exists():
            assert time.monotonic() < deadline, "the test worker never became ready"
            time.sleep(0.2)

    def stop(self):
        for process in self.processes:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process in self.processes:
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=10)


@pytest.fixture
def instance(api, tmp_path):
    running = Instance(api, tmp_path)
    yield running
    running.stop()


def as_operator(api):
    scopes = [
        "project:create",
        "project:list",
        "project:read",
        "workspace_root:list",
        "workspace_entry:list",
        "asset:create",
        "asset:read",
        "job:create",
        "job:read",
        "job_event:list",
        "job_item:list",
    ]
    return token(api, "admin", scopes)


def ingest(cli, api, secret):
    created = cli("projects", "create", "--name", "Acervo E2E", "--json", token=secret)
    assert created.code == 0, created.err
    project = created.json()["data"]["projectId"]
    root = str(api.env.root_id)
    folder = cli("workspace", "ls", root, "--json", token=secret).json()["items"][0]["entryId"]
    entry = cli("workspace", "ls", root, "--parent", folder, "--json", token=secret).json()[
        "items"
    ][0]["entryId"]
    asset = cli("assets", "add", project, entry, "--json", token=secret)
    assert asset.code == 0, asset.err
    assert asset.json()["data"]["state"] == "ready"
    return project


def plan(api, project, kind):
    """The stand-in ProcessingPlan authority (EPIC-029): one stage per image."""
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", "standard", item=image) for image in IMAGES
    )
    api.plans.known[(uuid.UUID(project), plan_id)] = Plan(plan_id, "1.0.0", units)
    return str(plan_id)


def test_epic_020_e2e_the_operator_runs_a_job_through_the_cli(api, cli, instance):
    secret = as_operator(api)
    project = ingest(cli, api, secret)
    instance.supervise()
    instance.test_worker()
    created = cli(
        "jobs",
        "create",
        project,
        "--plan",
        plan(api, project, "test.ok"),
        "--json",
        token=secret,
        plans=api.plans,
    )
    assert created.code == 0, created.err
    job = created.json()["data"]["jobId"]
    waited = cli("jobs", "wait", job, "--timeout", "120", token=secret)
    assert waited.code == 0, (waited.err, (instance.logs / "supervise.out").read_text()[-2000:])
    assert waited.out.strip() == "succeeded"
    items = cli("jobs", "items", job, "--json", token=secret).json()["items"]
    assert [item["key"] for item in items] == list(IMAGES)
    assert {item["state"] for item in items} == {"succeeded"}
    assert all(item["resultRef"].startswith("artifacts://") for item in items)
    assert all(item["waitReason"] is None for item in items)
    events = cli("jobs", "events", job, "--follow", "--json", "--timeout", "30", token=secret)
    assert events.code == 0, events.err
    types = [json.loads(line)["type"] for line in events.out.splitlines()]
    assert types.count("ItemStateChanged") >= len(IMAGES) and types[-1] == "JobStateChanged"
    reconciled = cli("ops", "reconcile", DSGEOREF_JOBS_DSN=api.env.dsn)
    assert reconciled.code == 0, reconciled.err


def test_epic_020_e2e_the_production_worker_fails_closed_on_unknown_kinds(api, cli, instance):
    secret = as_operator(api)
    project = ingest(cli, api, secret)
    instance.supervise()
    instance.production_worker()
    created = cli(
        "jobs",
        "create",
        project,
        "--plan",
        plan(api, project, "geo.match"),
        "--json",
        token=secret,
        plans=api.plans,
    )
    assert created.code == 0, created.err
    job = created.json()["data"]["jobId"]
    waited = cli("jobs", "wait", job, "--timeout", "120", token=secret)
    assert waited.code == 11, (waited.err, (instance.logs / "worker.out").read_text()[-2000:])
    items = cli("jobs", "items", job, "--json", token=secret).json()["items"]
    assert {item["state"] for item in items} == {"failed"}
    assert {item["failureCode"] for item in items} == {"unknown_kind"}
