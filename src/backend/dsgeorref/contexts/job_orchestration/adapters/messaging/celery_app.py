"""Celery application for BC-010 (EPIC-015; REQ-WORKER-002/003/004).

PostgreSQL is the authority: no result backend, JSON only, late acknowledgement after
the authoritative commit, redelivery when a worker process is lost, prefetch 1 and
recycled prefork children. Queues are durable and declared from the contract; each
task queue dead-letters into the quarantine queue, which no worker consumes.
"""

from celery import Celery
from kombu.entity import Exchange, Queue

from .topology import Topology


def build_celery(broker_url: str, topology: Topology | None = None) -> Celery:
    topology = topology or Topology.load()
    app = Celery("dsgeorref-jobs", broker=broker_url, set_as_current=False)
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        result_backend=None,
        task_ignore_result=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        task_acks_on_failure_or_timeout=True,
        worker_prefetch_multiplier=topology.prefetch,
        worker_max_tasks_per_child=topology.max_tasks_per_child,
        worker_max_memory_per_child=topology.max_memory_per_child_kib,
        worker_hijack_root_logger=False,
        task_default_delivery_mode="persistent",
        task_create_missing_queues=False,
        task_queues=task_queues(topology),
        task_default_exchange=topology.task_exchange,
        broker_transport_options={"confirm_publish": True},
        broker_connection_retry_on_startup=True,
    )
    return app


def task_queues(topology: Topology) -> list[Queue]:
    tasks = Exchange(topology.task_exchange, type="direct", durable=True)
    dead_letter = {"x-dead-letter-exchange": topology.quarantine_exchange}
    return [
        Queue(name, exchange=tasks, routing_key=name, durable=True, queue_arguments=dead_letter)
        for name in topology.queues.values()
    ]


def quarantine_queue(topology: Topology) -> Queue:
    exchange = Exchange(topology.quarantine_exchange, type="fanout", durable=True)
    return Queue(topology.quarantine_queue, exchange=exchange, durable=True)


def declare(app: Celery, topology: Topology) -> None:
    """Declare the quarantine first, then the task queues that dead-letter into it."""
    with app.connection_for_write() as connection:
        channel = connection.default_channel
        for queue in (quarantine_queue(topology), *task_queues(topology)):
            queue(channel).declare()
