"""In-process runner for direct-mode jobs, and the shape a Celery worker reuses (#174).

A handler receives the TaskEnvelope and a `Context` bound to its attempt (EPIC-016, #196):

- `context()` is a safe point: it extends the lease and raises Cancelled when the job
  asked running work to stop;
- `context.save(compat_digest, ref)` records a resumable point under the lease;
- `context.restore(compat_digest)` returns the latest checkpoint this attempt may reuse,
  or None to start from scratch (spec and compat digests must both match);
- the handler returns the result reference, or None. It becomes visible only with the
  success commit (REQ-EPIC-018); a failed or cancelled attempt publishes nothing.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    RESOURCE_CLASSES,
    JobError,
    check_digest,
    check_ref,
)

from .engine import Engine, Lease


class Cancelled(Exception):
    """Raised at a safe point when cancellation was requested."""


class TaskFailure(Exception):
    """A handler's classified failure (REQ-WORKER-006)."""

    def __init__(self, failure_class: str, code: str) -> None:
        super().__init__(code)
        self.failure_class, self.code = failure_class, code


class Context:
    """What a handler may do with its running attempt; every call is fenced by the lease."""

    def __init__(self, engine: Engine, lease: Lease) -> None:
        self.engine, self.lease = engine, lease

    @property
    def placement(self) -> dict[str, Any]:
        """Where the stage runs (EPIC-019): gpuDevice (index or None), fallback ("cpu" or None)."""
        return dict(self.lease.placement)

    def __call__(self) -> None:
        if self.engine.heartbeat(self.lease):
            raise Cancelled

    def save(self, compat_digest: str, ref: str) -> None:
        compat, checked = _handler_value("invalid_checkpoint", compat_digest, ref)
        self.engine.save_checkpoint(self.lease, compat, checked)

    def restore(self, compat_digest: str) -> str | None:
        (compat,) = _handler_value("invalid_checkpoint", compat_digest)
        return self.engine.checkpoint(self.lease, compat)


def _handler_value(code: str, digest: Any, ref: Any = None) -> tuple[str, ...]:
    """Validate what a handler hands over. A bad value is the handler's bug: retrying would
    repeat it, so it is a permanent failure (resumable by command), never a crash."""
    try:
        values = (check_digest(digest),)
        return values if ref is None else (*values, check_ref(ref))
    except JobError as error:
        raise TaskFailure("permanent", code) from error


def _result(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return check_ref(value)
    except JobError as error:
        raise TaskFailure("permanent", "invalid_result") from error


Handler = Callable[[dict[str, Any], Context], str | None]


class Supervisor(Protocol):
    """Runs the handler of a supervised kind out of the worker process (EPIC-067).

    `run` returns what the handler returned, or raises what the in-process call would:
    Cancelled, TaskFailure (including transient stage_timeout and handler_crashed) or
    JobError lease_lost. Nothing the handler started survives the call."""

    def supervises(self, kind: str) -> bool: ...

    def run(
        self, kind: str, handler: Handler, envelope: dict[str, Any], context: Context
    ) -> Any: ...


class Runner:
    def __init__(
        self,
        engine: Engine,
        handlers: Mapping[str, Handler],
        supervisor: Supervisor | None = None,
    ) -> None:
        self.engine, self.handlers, self.supervisor = engine, dict(handlers), supervisor

    def run_once(self, classes: Sequence[str] = tuple(RESOURCE_CLASSES)) -> bool:
        """Run one direct-mode unit if any is ready; False when there was nothing to do."""
        lease = self.engine.acquire(classes, ("direct",))
        if lease is None:
            return False
        self.execute(lease)
        return True

    def execute(self, lease: Lease) -> None:
        try:
            self._run(lease)
        except JobError as error:
            if error.code != "lease_lost":
                raise
            # Another owner holds the unit now, or containment fenced it off: whatever
            # this attempt still tries to commit (result, failure, stop) is discarded.

    def _run(self, lease: Lease) -> None:
        handler = self.handlers.get(lease.envelope["kind"])
        try:
            if handler is None:
                # Nothing can ever run this task: retrying would loop forever.
                raise TaskFailure("poison", "unknown_kind")
            result = _result(self._call(handler, lease))
        except Cancelled:
            self.engine.stop(lease)
        except TaskFailure as failure:
            self.engine.fail(lease, failure.failure_class, failure.code)
        except JobError:
            raise
        except Exception:
            # An unexpected handler crash is a transient failure, retried by policy.
            self.engine.fail(lease, "transient", "handler_crashed")
        else:
            self.engine.succeed(lease, result)

    def _call(self, handler: Handler, lease: Lease) -> Any:
        kind, context = lease.envelope["kind"], Context(self.engine, lease)
        if self.supervisor is not None and self.supervisor.supervises(kind):
            return self.supervisor.run(kind, handler, lease.envelope, context)
        return handler(lease.envelope, context)
