"""STORY-0077 (#189): one core for the direct runner and the Celery task (REQ-TOP-001).

Also the drain admission of REQ-WORKER-010 and quarantine of invalid messages.
"""

import uuid

import pytest
from celery.exceptions import Reject
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_worker,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
    quarantine_queue,
    task_queues,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.publisher import CeleryPublisher
from dsgeorref.contexts.job_orchestration.adapters.messaging.tasks import register
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from dsgeorref.contexts.job_orchestration.application.jobs.runner import TaskFailure

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


class Drain:
    """Stand-in for BC-002 DrainReports."""

    def __init__(self, state=None, error=None):
        self.state, self.error, self.reports = state, error, []

    def active(self):
        if self.error:
            raise self.error
        if self.state is None:
            return None
        return {"operationId": str(uuid.uuid4()), "state": self.state, "deadline": "x"}

    def transition(self, drain_id, target):
        self.reports.append(target)
        return {"operationId": str(drain_id), "state": target, "deadline": "x"}


def handler(calls, fail_on=None):
    def run(envelope, checkpoint):
        checkpoint()
        calls.append(envelope["payload_ref"])
        if envelope["payload_ref"].endswith(f"/{fail_on}"):
            raise TaskFailure("permanent", "bad_input")

    return run


def summary(jobs, job_id):
    job = jobs.get(job_id)
    units = [(u["position"], u["state"], u["attempts"]) for u in jobs.units(job_id)]
    events = [e["type"] for e in jobs.events(job_id, 0, 200)]
    return job["state"], job["progress"], units, events


def deliveries(app, topology):
    """Take the task messages from the broker as a Celery consumer would."""
    queue = {q.name: q for q in task_queues(topology)}[topology.queue_for("standard")]
    with app.connection_for_read() as connection, connection.SimpleQueue(queue) as simple:
        found = []
        while True:
            try:
                message = simple.get(timeout=1)
            except simple.Empty:
                return found
            found.append(message.payload[0])
            message.ack()


def run_worker_mode(jobs, plans, dsn, worker, broker_url, units, fail_on=None):
    topology = Topology.load()
    app = build_celery(broker_url, topology)
    declare(app, topology)
    task = register(app, topology, worker)
    deliveries(app, topology)  # start empty
    plan = plans.add(PROJECT, units)
    job = jobs.create(ACTOR, PROJECT, f"w-{uuid.uuid4().hex}", plan, "worker")
    dispatcher = build_dispatcher(dsn, CeleryPublisher(app, topology))
    outcomes = []
    while dispatcher.run_once():
        for args in deliveries(app, topology):
            outcomes.append(task(*args))
    return job, outcomes


@pytest.mark.parametrize("fail_on", (None, 1))
def test_req_top_001_direct_and_worker_reach_the_same_result(service, broker_url, fail_on):
    jobs, plans, dsn = service
    calls = []
    worker = build_worker(dsn, "core", {"classic.match": handler(calls, fail_on)}, Drain())
    direct = jobs.create(ACTOR, PROJECT, f"d-{uuid.uuid4().hex}", plans.add(PROJECT, 3), "direct")
    while worker.poll():
        pass
    queued, outcomes = run_worker_mode(jobs, plans, dsn, worker, broker_url, 3, fail_on)
    assert outcomes == ["ran"] * 3
    assert summary(jobs, direct["id"]) == summary(jobs, queued["id"])
    assert len(calls) == 6
    assert summary(jobs, direct["id"])[0] == ("partial" if fail_on else "succeeded")


def test_duplicate_delivery_runs_once(service):
    jobs, plans, dsn = service
    calls = []
    worker = build_worker(dsn, "w", {"classic.match": handler(calls)}, Drain())
    topology = Topology.load()
    app = build_celery("memory://", topology)
    task = register(app, topology, worker)
    deliveries(app, topology)
    jobs.create(ACTOR, PROJECT, f"dup-{uuid.uuid4().hex}", plans.add(PROJECT, 1), "worker")
    build_dispatcher(dsn, CeleryPublisher(app, topology)).run_once()
    (args,) = deliveries(app, topology)
    assert [task(*args), task(*args)] == ["ran", "duplicate"]
    assert len(calls) == 1


@pytest.mark.parametrize(
    "args,kwargs",
    (
        (({"job_id": "x"},), {}),
        (("text",), {}),
        ((), {}),
        (({}, {}), {}),
        ((), {"envelope": {}}),
    ),
)
def test_invalid_message_is_rejected_without_requeue(service, args, kwargs):
    _jobs, _plans, dsn = service
    topology = Topology.load()
    app = build_celery("memory://", topology)
    task = register(app, topology, build_worker(dsn, "w", {}, Drain()))
    with pytest.raises(Reject) as rejected:
        task(*args, **kwargs)
    assert rejected.value.requeue is False


@pytest.mark.parametrize("drain", (Drain("accepted"), Drain("draining"), Drain(error=OSError())))
def test_req_worker_010_no_admission_while_draining(service, drain):
    jobs, plans, dsn = service
    calls = []
    worker = build_worker(dsn, "w", {"classic.match": handler(calls)}, drain)
    direct = jobs.create(ACTOR, PROJECT, f"dr-{uuid.uuid4().hex}", plans.add(PROJECT, 1), "direct")
    assert worker.poll() is False
    published = []
    jobs.create(ACTOR, PROJECT, f"dq-{uuid.uuid4().hex}", plans.add(PROJECT, 1), "worker")
    build_dispatcher(dsn, lambda kind, payload: published.append((kind, payload))).run_once()
    (envelope,) = [payload for kind, payload in published if kind == "TaskReady"]
    assert worker.deliver(envelope) == "draining"
    assert calls == [] and [u["state"] for u in jobs.units(direct["id"])] == ["pending"]
    assert worker.ready() == {"ready": False, "admission": False, "database": True}
    drain.state, drain.error = None, None
    assert worker.poll() is True and worker.deliver(envelope) == "ran"
    assert worker.ready()["ready"] is True


def test_readiness_reports_an_unreachable_database(jobs_db):
    worker = build_worker("postgresql://127.0.0.1:1/jobs", "w", {}, Drain())
    assert worker.ready() == {"ready": False, "admission": True, "database": False}


def test_quarantine_dead_letters_on_rabbitmq(broker_url):
    """A rejected task message lands in the quarantine queue (RabbitMQ only)."""
    if broker_url.startswith("memory"):
        pytest.skip("dead-lettering needs RabbitMQ")
    topology = Topology.load()
    app = build_celery(broker_url, topology)
    declare(app, topology)
    batch = {q.name: q for q in task_queues(topology)}["dsgeorref.batch"]
    with (
        app.connection_for_write() as connection,
        connection.SimpleQueue(quarantine_queue(topology)) as quarantine,
        connection.SimpleQueue(batch) as tasks,
    ):
        quarantine.clear()
        tasks.clear()
        tasks.put({"not": "an envelope"}, serializer="json")
        tasks.get(timeout=5).reject(requeue=False)
        kept = quarantine.get(timeout=5)
        assert kept.payload == {"not": "an envelope"}
        kept.ack()
