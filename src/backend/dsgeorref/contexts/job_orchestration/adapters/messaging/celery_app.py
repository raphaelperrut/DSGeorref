"""Celery application for BC-010 (EPIC-015; REQ-WORKER-002/003/004).

PostgreSQL is the authority: no result backend, JSON only, late acknowledgement after
the authoritative commit, redelivery when a worker process is lost, prefetch 1 and
recycled prefork children. Queues are durable and declared from the contract.
"""

from celery import Celery
from kombu import Exchange, Queue

from .topology import Topology


def build_celery(broker_url: str, topology: Topology | None = None) -> Celery:
    topology = topology or Topology.load()
    tasks = Exchange(topology.task_exchange, type="direct", durable=True)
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
        task_queues=[
            Queue(name, exchange=tasks, routing_key=name, durable=True)
            for name in topology.queues.values()
        ],
        task_default_exchange=topology.task_exchange,
        broker_transport_options={"confirm_publish": True},
        broker_connection_retry_on_startup=True,
    )
    return app
