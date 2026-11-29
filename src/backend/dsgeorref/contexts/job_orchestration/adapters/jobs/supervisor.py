"""Run a stage handler in a supervised child process (EPIC-067 Lote 1, REQ-WORKER-004).

The child is spawned (a fresh interpreter: no inherited connections, locks or threads),
leads a session of its own and so a process group that also holds whatever it starts.
It reports `ready` once the group exists, then runs the handler with a Context whose
calls travel over the pipe; the worker answers them through the real, lease-fenced
Context.

The worker heartbeats every `heartbeat_seconds` whatever the handler does. When the job
asks running work to stop, the lease is lost or the wall clock runs out, it kills the
group: SIGTERM, then SIGKILL after the grace. When the stage ends for any reason, what is
left of the group is killed, so nothing the stage started outlives it (decisions 1-4,
7 of #231). Linux only: setsid and killpg.
"""

import multiprocessing
import os
import signal
import time
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any

from dsgeorref.contexts.job_orchestration.application.jobs.runner import (
    Cancelled,
    Context,
    Handler,
    TaskFailure,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import (
    StageLimits,
    SupervisionProfile,
)

SPAWN = multiprocessing.get_context("spawn")
Clock = Callable[[], float]


class ProcessSupervisor:
    def __init__(self, profile: SupervisionProfile, clock: Clock = time.monotonic) -> None:
        self.profile, self.clock = profile, clock

    def supervises(self, kind: str) -> bool:
        return self.profile.limits(kind) is not None

    def run(self, kind: str, handler: Handler, envelope: dict[str, Any], context: Context) -> Any:
        limits = self.profile.limits(kind)
        if limits is None:
            raise ValueError(f"{kind} is not a supervised kind")
        parent, child = SPAWN.Pipe()
        process = SPAWN.Process(
            target=_child, args=(child, handler, envelope, context.placement), name=kind
        )
        try:
            process.start()
        except OSError:
            parent.close()
            raise  # no process could be created now: transient, retried by policy
        except Exception:
            # A handler that cannot be sent to a fresh interpreter (a lambda, a closure)
            # never can: a configuration error, not something a retry fixes.
            parent.close()
            raise TaskFailure("permanent", "handler_not_isolable") from None
        finally:
            child.close()
        session = _Session(process, parent, context, limits, self.profile.heartbeat_seconds)
        try:
            return session.serve(self.clock)
        finally:
            session.finish()
            parent.close()


class _Session:
    """The worker's side of one supervised stage."""

    def __init__(
        self,
        process: Any,
        conn: Connection,
        context: Context,
        limits: StageLimits,
        heartbeat: int,
    ) -> None:
        self.process, self.conn, self.context = process, conn, context
        self.limits, self.heartbeat = limits, heartbeat
        self.ready = self.cancelling = False

    def serve(self, clock: Clock) -> Any:
        start = clock()
        deadline, beat = start + self.limits.wall_clock_seconds, start + self.heartbeat
        while True:
            if self.conn.poll(max(0.0, min(deadline, beat) - clock())):
                try:
                    message = self.conn.recv()
                except (EOFError, OSError):
                    # The child is gone without an outcome (killed, crashed interpreter).
                    raise TaskFailure("transient", "handler_crashed") from None
                if message[0] in OUTCOMES:
                    return OUTCOMES[message[0]](message)
                if self._answer(message):
                    # Cancellation seen at a safe point: the handler gets the grace to stop.
                    deadline = min(deadline, clock() + self.limits.grace_seconds)
            now = clock()
            if now >= deadline:
                if self.cancelling:
                    raise Cancelled
                raise TaskFailure("transient", "stage_timeout")
            if now >= beat:
                self._beat()
                beat = now + self.heartbeat

    def _beat(self) -> None:
        """Decision 4: a cancellation seen by the heartbeat ends the stage at once (finish
        kills the group), unless the handler already learnt of it at a safe point and is
        within its grace. A lost lease (JobError) ends it too."""
        try:
            self.context()
        except Cancelled:
            if not self.cancelling:
                raise

    def _answer(self, message: tuple[Any, ...]) -> bool:
        """Serve one Context call of the child; True when it learnt of a cancellation."""
        if message[0] == "ready":
            self.ready = True
            return False
        try:
            reply: tuple[Any, ...] = ("ok", CALLS[message[0]](self.context, *message[1:]))
        except Cancelled:
            self.cancelling = True
            reply = ("cancel",)
        except TaskFailure as failure:
            reply = ("fail", failure.failure_class, failure.code)
        except (KeyError, TypeError):
            raise TaskFailure("permanent", "protocol_violation") from None
        self.conn.send(reply)
        return self.cancelling

    def finish(self) -> None:
        """Whatever the outcome, nothing the stage started outlives it, and the outcome is
        committed only after that (decision 5): SIGTERM to the group, SIGKILL after the
        grace. A stage that already ended leaves at most stray grandchildren, so the grace
        costs nothing then. Before `ready` the group may not exist, so only the child is
        signalled; the child itself is always killed last, so the join cannot hang."""
        self._signal(signal.SIGTERM)
        self.process.join(self.limits.grace_seconds)
        self._signal(signal.SIGKILL)
        if self.process.is_alive():
            self.process.kill()
        self.process.join()

    def _signal(self, number: int) -> None:
        try:
            if self.ready:
                os.killpg(self.process.pid, number)
            elif self.process.is_alive():
                os.kill(self.process.pid, number)
        except ProcessLookupError:
            pass  # already gone


def _failure(message: tuple[Any, ...]) -> Any:
    raise TaskFailure(str(message[1]), str(message[2]))


def _cancelled(_message: tuple[Any, ...]) -> Any:
    raise Cancelled


def _crashed(_message: tuple[Any, ...]) -> Any:
    raise TaskFailure("transient", "handler_crashed")


OUTCOMES: dict[str, Callable[[tuple[Any, ...]], Any]] = {
    "done": lambda message: message[1],
    "failed": _failure,
    "cancelled": _cancelled,
    "crashed": _crashed,
}
CALLS: dict[str, Callable[..., Any]] = {
    "safe": lambda context: context(),
    "save": lambda context, compat, ref: context.save(compat, ref),
    "restore": lambda context, compat: context.restore(compat),
}


class _ChildContext:
    """The Context a supervised handler sees: each call is answered by the worker."""

    def __init__(self, conn: Connection, placement: dict[str, Any]) -> None:
        self.conn, self._placement = conn, placement

    @property
    def placement(self) -> dict[str, Any]:
        return dict(self._placement)

    def __call__(self) -> None:
        self._ask("safe")

    def save(self, compat_digest: str, ref: str) -> None:
        self._ask("save", compat_digest, ref)

    def restore(self, compat_digest: str) -> str | None:
        value: str | None = self._ask("restore", compat_digest)
        return value

    def _ask(self, *message: Any) -> Any:
        self.conn.send(message)
        reply = self.conn.recv()
        if reply[0] == "ok":
            return reply[1]
        if reply[0] == "cancel":
            raise Cancelled
        raise TaskFailure(reply[1], reply[2])


def _child(conn: Connection, handler: Handler, envelope: dict[str, Any], placement: Any) -> None:
    os.setsid()  # the child leads a new process group: killpg reaches all it starts
    conn.send(("ready",))
    outcome: tuple[Any, ...]
    try:
        result = handler(envelope, _ChildContext(conn, placement))  # type: ignore[arg-type]
    except Cancelled:
        outcome = ("cancelled",)
    except TaskFailure as failure:
        outcome = ("failed", failure.failure_class, failure.code)
    except BaseException:
        outcome = ("crashed",)
    else:
        outcome = ("done", result)
    try:
        conn.send(outcome)
    except Exception:
        conn.send(("failed", "permanent", "invalid_result"))  # a result that cannot travel
    conn.close()
