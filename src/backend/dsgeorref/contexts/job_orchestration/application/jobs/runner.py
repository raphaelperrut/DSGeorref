"""In-process runner for direct-mode jobs, and the shape a Celery worker reuses (#174).

A handler receives the TaskEnvelope and a `Context` bound to its attempt (EPIC-016, #196):

- `context()` is a safe point: it extends the lease and raises Cancelled when the job
  asked running work to stop;
- `context.save(manifest, ref, content_digest)` records a resumable point under the lease.
  The manifest declares format, code version, input hashes and schema versions; the server
  derives the compatibility digest from it (EPIC-066, domain/jobs/checkpoints.py);
- `context.restore(manifest)` returns the ref of the latest checkpoint this attempt may
  reuse, or None to start from scratch. Spec and manifest must both match, and the content
  must still have the digest it was saved with: the Runner's verifier reads it (ref ->
  SHA-256). Without a verifier nothing is reused (fail-closed, ADR-038). Every restore
  leaves its outcome in jobs.checkpoint_decisions (EPIC-066 Lote 2);
- the handler returns the result reference, or None. It becomes visible only with the
  success commit (REQ-EPIC-018); a failed or cancelled attempt publishes nothing.
"""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.checkpoints import check_manifest
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    RESOURCE_CLASSES,
    JobError,
    check_digest,
    check_ref,
)

from .engine import Engine, Lease

Verifier = Callable[[str], str]


class Cancelled(Exception):
    """Raised at a safe point when cancellation was requested."""


class TaskFailure(Exception):
    """A handler's classified failure (REQ-WORKER-006)."""

    def __init__(self, failure_class: str, code: str) -> None:
        super().__init__(code)
        self.failure_class, self.code = failure_class, code


class Context:
    """What a handler may do with its running attempt; every call is fenced by the lease."""

    def __init__(self, engine: Engine, lease: Lease, verifier: Verifier | None = None) -> None:
        self.engine, self.lease, self.verifier = engine, lease, verifier

    @property
    def placement(self) -> dict[str, Any]:
        """Where the stage runs (EPIC-019): gpuDevice (index or None), fallback ("cpu" or None)."""
        return dict(self.lease.placement)

    def __call__(self) -> None:
        if self.engine.heartbeat(self.lease):
            raise Cancelled

    def save(self, manifest: Any, ref: str, content_digest: str) -> None:
        manifest, ref, content = _handler_value(manifest, ref, content_digest)
        self.engine.save_checkpoint(self.lease, manifest, ref, content)

    def restore(self, manifest: Any) -> str | None:
        (manifest,) = _handler_value(manifest)
        found = self.engine.checkpoint(self.lease, manifest)
        if found is None:
            return None  # the engine recorded why (none or incompatible)
        outcome = self._verified(found)
        self.engine.checkpoint_decided(self.lease, found, outcome)
        return found["ref"] if outcome == "reused" else None

    def _verified(self, found: dict[str, Any]) -> str:
        """Read the candidate's content outside any transaction (EPIC-066 Lote 2)."""
        if self.verifier is None:
            return "unverified"
        try:
            intact = self.verifier(found["ref"]) == found["content_digest"]
        except Exception:  # an unreadable checkpoint is as good as a changed one
            intact = False
        return "reused" if intact else "digest_mismatch"


def _handler_value(manifest: Any, *refs: Any) -> tuple[Any, ...]:
    """Validate what a handler hands over: (manifest[, ref, content digest]). A bad value is
    the handler's bug: retrying would repeat it, so it is a permanent failure (resumable by
    command), never a crash."""
    try:
        values: tuple[Any, ...] = (check_manifest(manifest),)
        if refs:
            values += (check_ref(refs[0]), check_digest(refs[1]))
        return values
    except JobError as error:
        raise TaskFailure("permanent", "invalid_checkpoint") from error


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
        verifier: Verifier | None = None,
    ) -> None:
        self.engine, self.handlers, self.supervisor = engine, dict(handlers), supervisor
        self.verifier = verifier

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
        kind, context = lease.envelope["kind"], Context(self.engine, lease, self.verifier)
        if self.supervisor is not None and self.supervisor.supervises(kind):
            return self.supervisor.run(kind, handler, lease.envelope, context)
        return handler(lease.envelope, context)
