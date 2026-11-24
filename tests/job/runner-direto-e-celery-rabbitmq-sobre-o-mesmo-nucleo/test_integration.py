"""STORY-0079/0080 (#191, #192): real RabbitMQ, real Celery workers, faults and load.

Runs only where a broker exists (CI sets FOUNDATION_BROKER_URL). Every test ends with the
EPIC-014 invariants: one open attempt per running unit, gapless events, every event in
the outbox.
"""

import importlib.util
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_engine,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
    quarantine_queue,
    task_queues,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.maintenance import (
    MaintenancePublisher,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.publisher import CeleryPublisher
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from kombu import Exchange

BROKER = os.environ.get("FOUNDATION_BROKER_URL")
pytestmark = pytest.mark.skipif(not BROKER, reason="needs RabbitMQ (FOUNDATION_BROKER_URL)")
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()
LEASE = 3
TERMINAL = {"succeeded", "partial", "failed", "cancelled"}

spec = importlib.util.spec_from_file_location(
    "epic014_faults",
    ROOT / "tests/job/modelo-de-job-e-maquina-de-estados-no-postgresql/test_fault_injection.py",
)
faults = importlib.util.module_from_spec(spec)
spec.loader.exec_module(faults)
invariants = faults.invariants


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        return connection.execute(query, values).fetchall()


class Workers:
    """Real worker processes, each in its own process group so a kill takes the pool too."""

    def __init__(self, dsn, logs):
        self.dsn, self.logs, self.processes = dsn, logs, {}

    def start(self, name, slow=0.0, concurrency=1, extra_env=None):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src/backend"), **(extra_env or {})}
        argv = [sys.executable, str(Path(__file__).with_name("real_worker.py"))]
        argv += [self.dsn, BROKER, name, str(self.logs), str(slow), str(LEASE), str(concurrency)]
        self.processes[name] = subprocess.Popen(argv, env=env, start_new_session=True)
        wait_for(lambda: (self.logs / f"{name}.ready").exists(), 60, f"{name} ready")

    def kill(self, name):
        os.killpg(self.processes[name].pid, signal.SIGKILL)
        self.processes.pop(name).wait(timeout=10)

    def stop(self):
        for process in self.processes.values():
            os.killpg(process.pid, signal.SIGTERM)  # warm shutdown
        for process in self.processes.values():
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
        self.processes.clear()

    def started(self):
        lines = []
        for log in self.logs.glob("*.log"):
            lines += [line.split() for line in log.read_text().splitlines()]
        return lines


def wait_for(condition, seconds, what):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture
def broker():
    topology = Topology.load()
    app = build_celery(BROKER, topology)
    declare(app, topology)
    with app.connection_for_write() as connection:
        channel = connection.default_channel
        for queue in (*task_queues(topology), quarantine_queue(topology)):
            queue(channel).purge()
    return app, topology


@pytest.fixture
def workers(jobs_db, tmp_path):
    with psycopg.connect(jobs_db) as connection:
        connection.execute("TRUNCATE identity.drains, identity.outbox CASCADE")
    pool = Workers(jobs_db, tmp_path)
    yield pool
    pool.stop()


def settle(dsn, app, topology, job_ids, seconds=90):
    """Play the supervisor: dispatch and recover until every job is terminal."""
    dispatcher = build_dispatcher(dsn, CeleryPublisher(app, topology))
    supervisor = build_engine(dsn, "supervisor", LEASE)

    def done():
        dispatcher.run_once()
        supervisor.recover(redeliver_after=2 * LEASE)
        states = sql(dsn, "SELECT state FROM jobs.jobs WHERE id = ANY(%s)", (job_ids,))
        return len(states) == len(job_ids) and all(s in TERMINAL for (s,) in states)

    wait_for(done, seconds, "jobs to settle")


def create(service, units, n=1):
    jobs, plans, _dsn = service
    return [
        jobs.create(ACTOR, PROJECT, f"it-{uuid.uuid4().hex}", plans.add(PROJECT, units), "worker")[
            "id"
        ]
        for _ in range(n)
    ]


def test_real_worker_runs_jobs_end_to_end(service, broker, workers):
    app, topology = broker
    dsn = service[2]
    workers.start("w1", concurrency=2)
    job_ids = create(service, units=3, n=3)
    settle(dsn, app, topology, job_ids)
    assert sql(dsn, "SELECT DISTINCT state FROM jobs.jobs WHERE id = ANY(%s)", (job_ids,)) == [
        ("succeeded",)
    ]
    assert len(workers.started()) == 9
    invariants(dsn)


def test_killed_worker_is_redelivered_and_fenced(service, broker, workers):
    app, topology = broker
    dsn = service[2]
    workers.start("doomed", slow=30)
    (job_id,) = create(service, units=1)
    build_dispatcher(dsn, CeleryPublisher(app, topology)).run_once()
    wait_for(lambda: workers.started(), 30, "the unit to start")
    workers.kill("doomed")  # pool and all: the message was never acknowledged
    workers.start("survivor")
    settle(dsn, app, topology, [job_id])
    (unit,) = sql(
        dsn, "SELECT id, state, attempts FROM jobs.work_units WHERE job_id = %s", (job_id,)
    )
    assert unit[1:] == ("succeeded", 2)
    attempts = sql(
        dsn, "SELECT state FROM jobs.attempts WHERE work_unit_id = %s ORDER BY number", (unit[0],)
    )
    assert attempts == [("expired",), ("succeeded",)]
    assert len(workers.started()) == 2  # the redelivered copy was fenced, not run again
    invariants(dsn)


def test_duplicate_message_runs_once(service, broker, workers):
    app, topology = broker
    jobs, _plans, dsn = service
    published = []
    (job_id,) = create(service, units=1)
    build_dispatcher(dsn, lambda kind, payload: published.append((kind, payload))).run_once()
    (envelope,) = [payload for kind, payload in published if kind == "TaskReady"]
    publish = CeleryPublisher(app, topology)
    publish("TaskReady", envelope)
    publish("TaskReady", envelope)
    workers.start("w1", concurrency=2)
    wait_for(lambda: jobs.get(job_id)["state"] == "succeeded", 60, "job to succeed")
    time.sleep(2)  # let the second copy be consumed
    assert len(workers.started()) == 1
    invariants(dsn)


def test_invalid_messages_go_to_quarantine_and_the_worker_keeps_going(service, broker, workers):
    app, topology = broker
    dsn = service[2]
    workers.start("w1")
    batch = topology.queue_for("standard")
    exchange = Exchange(topology.task_exchange, type="direct", durable=True)
    oversized = {"schema_version": "1.0.0", "payload_ref": "plan://" + "x" * 270_000}
    absolute = {"schema_version": "1.0.0", "payload_ref": "/etc/passwd"}
    for envelope in (oversized, absolute):
        app.send_task(
            topology.task_name, args=[envelope], queue=batch, routing_key=batch, exchange=exchange
        )
    with app.producer_or_acquire() as producer:  # not JSON at all
        producer.publish(
            b"\x80\x04binary",
            exchange=exchange,
            routing_key=batch,
            content_type="application/x-python-serialize",
            content_encoding="binary",
            headers={"task": topology.task_name, "id": str(uuid.uuid4())},
        )
    job_ids = create(service, units=1)
    settle(dsn, app, topology, job_ids)
    with (
        app.connection_for_read() as connection,
        connection.SimpleQueue(quarantine_queue(topology)) as quarantine,
    ):
        wait_for(lambda: quarantine.qsize() >= 3, 30, "three quarantined messages")
        assert quarantine.qsize() == 3
    assert len(workers.started()) == 1
    invariants(dsn)


def test_broker_loss_keeps_the_outbox_until_it_returns(service, broker, workers):
    app, topology = broker
    dsn = service[2]
    (job_id,) = create(service, units=2)
    lost = build_celery("amqp://guest:guest@127.0.0.1:1//", topology)
    with pytest.raises(Exception):  # noqa: B017 - any transport error
        build_dispatcher(dsn, CeleryPublisher(lost, topology)).run_once()
    assert sql(dsn, "SELECT count(*) FROM jobs.outbox WHERE published_at IS NULL") == [(3,)]
    workers.start("w1")
    settle(dsn, app, topology, [job_id])
    assert sql(dsn, "SELECT state FROM jobs.jobs WHERE id = %s", (job_id,)) == [("succeeded",)]
    invariants(dsn)


def test_load_two_workers(service, broker, workers):
    """100 units over two worker processes with two children each."""
    app, topology = broker
    dsn = service[2]
    workers.start("w1", concurrency=2)
    workers.start("w2", concurrency=2)
    started = time.monotonic()
    job_ids = create(service, units=4, n=25)
    settle(dsn, app, topology, job_ids, seconds=180)
    elapsed = time.monotonic() - started
    assert sql(dsn, "SELECT DISTINCT state FROM jobs.jobs WHERE id = ANY(%s)", (job_ids,)) == [
        ("succeeded",)
    ]
    assert sql(
        dsn,
        "SELECT count(*) FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id "
        "WHERE u.job_id = ANY(%s) AND a.state = 'succeeded'",
        (job_ids,),
    ) == [(100,)]
    started_units = {unit for unit, _attempt in workers.started()}
    assert len(started_units) == 100 and len(workers.started()) == 100
    assert {log.stem for log in workers.logs.glob("*.log")} == {"w1", "w2"}
    print(f"load: 100 units in {elapsed:.1f}s")
    invariants(dsn)


def test_backup_and_restore_validation_through_a_real_worker(provenance, broker, workers):
    registry, dirs, dsn = provenance
    app, topology = broker
    actor = uuid.uuid4()
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO identity.accounts VALUES (%s, %s, %s, %s, 'active', 1, false)",
            (
                actor,
                f"ops-{actor.hex[:8]}",
                "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$aGFzaGhhc2g",
                "0" * 64,
            ),
        )
    workers.start(
        "maintenance",
        extra_env={
            "DSGEOREF_BACKUP_DIR": str(dirs["backups"]),
            "DSGEOREF_WORKSPACE_OBJECTS_DIR": str(dirs["objects"]),
        },
    )
    submit = MaintenancePublisher(app, topology)
    backup = registry.request(actor, None, "via worker")
    submit("backup", backup["id"])

    def state(table, identifier):
        with registry.uow() as store:
            return store.get(table, {"id": identifier})["state"]

    wait_for(lambda: state("backup_sets", backup["id"]) == "complete", 120, "backup")
    check = registry.validation(actor, backup["id"])
    submit("restore_validation", check["id"])
    wait_for(lambda: state("restore_validations", check["id"]) == "passed", 120, "validation")
