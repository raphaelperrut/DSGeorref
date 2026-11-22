"""The Celery task that hands a delivered TaskEnvelope to the shared Worker (#189)."""

from typing import Any

from celery import Celery
from celery.exceptions import Reject
from dsgeorref.contexts.job_orchestration.application.jobs.worker import Worker

from .topology import Topology


def register(app: Celery, topology: Topology, worker: Worker) -> Any:
    """Register `dsgeorref.jobs.run_unit`.

    The message is acknowledged after the task returns, i.e. after the engine
    committed. An invalid message is rejected without requeue and dead-letters into
    the quarantine queue; any other outcome is acknowledged because PostgreSQL keeps
    the unit (duplicate, draining, or already finished).
    """

    @app.task(name=topology.task_name)
    def run_unit(*args: Any, **kwargs: Any) -> str:
        envelope = args[0] if len(args) == 1 and not kwargs else None
        outcome = worker.deliver(envelope)
        if outcome == "invalid":
            raise Reject("invalid task message", requeue=False)
        return outcome

    return run_unit
