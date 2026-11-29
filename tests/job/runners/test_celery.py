"""STORY-0076 (#188): Celery application and publisher (REQ-WORKER-003/004, REQ-EPIC-015)."""

import uuid

import psycopg
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_dispatcher
from dsgeorref.contexts.job_orchestration.adapters.messaging.celery_app import (
    build_celery,
    declare,
    task_queues,
)
from dsgeorref.contexts.job_orchestration.adapters.messaging.publisher import CeleryPublisher
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from kombu import Exchange, Queue

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def test_application_settings_follow_the_contract():
    topology = Topology.load()
    conf = build_celery("memory://", topology).conf
    assert (conf.task_serializer, conf.accept_content) == ("json", ["json"])
    assert conf.task_acks_late and conf.task_reject_on_worker_lost
    assert conf.worker_prefetch_multiplier == 1
    assert conf.worker_max_tasks_per_child == topology.max_tasks_per_child
    assert conf.worker_max_memory_per_child == topology.max_memory_per_child_kib
    assert conf.result_backend is None and conf.task_ignore_result
    assert conf.task_create_missing_queues is False
    assert conf.broker_transport_options["confirm_publish"] is True
    queues = {queue.name: queue for queue in conf.task_queues}
    assert set(queues) == set(topology.queues.values())
    assert all(queue.durable for queue in queues.values())


def drain(app, queue, exchange=None, routing_key=None):
    """Consume everything from a queue; task queues are declared exactly as the app does."""
    if isinstance(queue, str):
        queue = Queue(queue, exchange=exchange, routing_key=routing_key, durable=True)
    with app.connection_for_read() as connection, connection.SimpleQueue(queue) as simple:
        messages = []
        while True:
            try:
                message = simple.get(timeout=1)
            except simple.Empty:
                return messages
            messages.append(message)
            message.ack()


def test_dispatch_publishes_tasks_and_events(service, broker_url):
    jobs, plans, dsn = service
    topology = Topology.load()
    app = build_celery(broker_url, topology)
    events = Exchange(topology.event_exchange, type="topic", durable=True)
    listener = f"test.events.{uuid.uuid4().hex}"
    drain(app, listener, events, "job.#")  # declare and bind before publishing
    declare(app, topology)
    queues = {queue.name: queue for queue in task_queues(topology)}
    for queue in queues.values():
        drain(app, queue)  # start from empty queues
    job = jobs.create(ACTOR, PROJECT, f"pub-{uuid.uuid4().hex}", plans.add(PROJECT, 2), "worker")
    assert build_dispatcher(dsn, CeleryPublisher(app, topology)).run_once() == 3
    delivered = drain(app, queues[topology.queue_for("standard")])
    assert len(delivered) == 2
    for message in delivered:
        assert message.headers["task"] == topology.task_name
        (envelope,), kwargs, _embed = message.payload
        assert kwargs == {} and envelope["job_id"] == str(job["id"])
        assert message.headers["id"] == envelope["attempt_id"]
        assert message.content_type == "application/json"
        assert len(message.body) < 2048  # identifiers only
    published = drain(app, listener, events, "job.#")
    assert [m.payload["event_type"] for m in published] == ["JobCreated"]
    assert published[0].delivery_info["routing_key"] == f"job.{job['id']}"


def test_no_lock_is_held_while_publishing(service):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, f"lock-{uuid.uuid4().hex}", plans.add(PROJECT, 1), "worker")
    probes = []

    def probe(kind, payload):
        # Another session must be able to lock the job and every outbox row right now.
        with psycopg.connect(dsn) as other:
            other.execute("SET lock_timeout = '1ms'")
            other.execute("SELECT 1 FROM jobs.jobs WHERE id = %s FOR UPDATE NOWAIT", (job["id"],))
            other.execute("SELECT 1 FROM jobs.outbox FOR UPDATE NOWAIT")
        probes.append(kind)

    assert build_dispatcher(dsn, probe).run_once() == 2
    assert sorted(probes) == ["JobEvent", "TaskReady"]
