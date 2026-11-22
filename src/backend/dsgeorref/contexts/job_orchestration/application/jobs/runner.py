"""In-process runner for direct-mode jobs, and the shape a Celery worker reuses (#174).

A handler receives the TaskEnvelope and a `checkpoint` callable. Calling it at safe
points extends the lease and raises Cancelled when the job asked running work to stop.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from dsgeorref.contexts.job_orchestration.domain.jobs.model import RESOURCE_CLASSES, JobError

from .engine import Engine, Lease


class Cancelled(Exception):
    """Raised by checkpoint() when cancellation was requested."""


class TaskFailure(Exception):
    """A handler's classified failure (REQ-WORKER-006)."""

    def __init__(self, failure_class: str, code: str) -> None:
        super().__init__(code)
        self.failure_class, self.code = failure_class, code


Handler = Callable[[dict[str, Any], Callable[[], None]], None]


class Runner:
    def __init__(self, engine: Engine, handlers: Mapping[str, Handler]) -> None:
        self.engine, self.handlers = engine, dict(handlers)

    def run_once(self, classes: Sequence[str] = tuple(RESOURCE_CLASSES)) -> bool:
        """Run one direct-mode unit if any is ready; False when there was nothing to do."""
        lease = self.engine.acquire(classes, ("direct",))
        if lease is None:
            return False
        self.execute(lease)
        return True

    def execute(self, lease: Lease) -> None:
        handler = self.handlers.get(lease.envelope["kind"])

        def checkpoint() -> None:
            if self.engine.heartbeat(lease):
                raise Cancelled

        try:
            if handler is None:
                # Nothing can ever run this task: retrying would loop forever.
                raise TaskFailure("poison", "unknown_kind")
            handler(lease.envelope, checkpoint)
            self.engine.succeed(lease)
        except Cancelled:
            self.engine.stop(lease)
        except TaskFailure as failure:
            self.engine.fail(lease, failure.failure_class, failure.code)
        except JobError as error:
            if error.code != "lease_lost":
                raise
            # Another owner holds the unit now; this attempt's effects are discarded.
        except Exception:
            # An unexpected handler crash is a transient failure, retried by policy.
            self.engine.fail(lease, "transient", "handler_crashed")
