"""Instance maintenance tasks on the maintenance queue (EPIC-015 Lote 3).

BC-013 backup and restore validation keep their state in schema `provenance`; a task
message carries only the id of the queued row. The handlers come from the BC-013
composition and decide what a redelivery means (a row no longer queued is a no-op).
"""

from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from celery import Celery
from celery.exceptions import Reject
from kombu.entity import Exchange

from .topology import Topology

MaintenanceHandler = Callable[[UUID], object]


class MaintenancePublisher:
    """`submit(operation, row_id)`: publish after the row was committed; raises on failure."""

    def __init__(self, app: Celery, topology: Topology) -> None:
        self.app, self.topology = app, topology
        self.exchange = Exchange(topology.task_exchange, type="direct", durable=True)

    def __call__(self, operation: str, identifier: UUID) -> None:
        if operation not in self.topology.maintenance_tasks or not isinstance(identifier, UUID):
            raise ValueError("unknown maintenance task")
        queue = self.topology.maintenance_queue
        self.app.send_task(
            self.topology.maintenance_tasks[operation],
            args=[str(identifier)],
            queue=queue,
            routing_key=queue,
            exchange=self.exchange,
            retry=True,
            retry_policy={"max_retries": 3, "interval_start": 0.2, "interval_step": 0.5},
        )


def register_maintenance(
    app: Celery, topology: Topology, handlers: Mapping[str, MaintenanceHandler]
) -> dict[str, Any]:
    """Register one task per known operation; anything but a single UUID text is rejected."""
    if set(handlers) - set(topology.maintenance_tasks):
        raise ValueError("unknown maintenance task")
    return {
        operation: app.task(name=topology.maintenance_tasks[operation])(_task(handler))
        for operation, handler in handlers.items()
    }


def _task(handler: MaintenanceHandler) -> Callable[..., str]:
    def run(*args: Any, **kwargs: Any) -> str:
        try:
            (text,) = args
            if kwargs or not isinstance(text, str):
                raise ValueError("bad arguments")
            identifier = UUID(text)
        except ValueError as error:
            raise Reject("invalid maintenance message", requeue=False) from error
        return str(handler(identifier))

    return run
