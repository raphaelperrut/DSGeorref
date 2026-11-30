"""Run a stage handler in a supervised child process (EPIC-067, REQ-WORKER-004).

The child is spawned (a fresh interpreter: no inherited connections, locks or threads),
leads a session of its own and is a subreaper, so whatever it starts stays in its
process tree, even a grandchild that leaves the group. It reports `ready`, then runs the
handler with a Context whose calls travel over the pipe; the worker answers them through
the real, lease-fenced Context. After its outcome it waits for the worker's `bye`, so
the worker can still see its tree when the stage ends.

The worker heartbeats every `heartbeat_seconds` whatever the handler does, and measures
the tree every `memory_sample_seconds` against the memory the governor reserved. The
stage ends when the job asks running work to stop, the lease is lost, the wall clock
runs out or the tree uses more than its reservation. Then, and whenever a stage ends,
the group and every process seen in the tree get SIGTERM and, after the grace, SIGKILL;
the outcome is committed only after that (decisions 1-7 of #231). Linux only.
"""

import contextlib
import logging
import multiprocessing
import os
import signal
import time
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any

from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.runner import (
    Cancelled,
    Context,
    Handler,
    TaskFailure,
)
from dsgeorref.contexts.job_orchestration.application.jobs.stages import (
    record,
    reserved_memory,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import (
    StageLimits,
    SupervisionProfile,
)

from .processes import Process, become_subreaper, identity, resident_bytes, signal_all, tree
from .registry import Entry, Registry

SPAWN = multiprocessing.get_context("spawn")
Clock = Callable[[], float]
LOG = logging.getLogger(__name__)


class ProcessSupervisor:
    def __init__(
        self,
        profile: SupervisionProfile,
        registry: Registry | None = None,
        clock: Clock = time.monotonic,
    ) -> None:
        if profile.kinds and registry is None:
            raise ValueError("supervised kinds need a registry of their stages")
        self.profile, self.registry, self.clock = profile, registry, clock

    def supervises(self, kind: str) -> bool:
        return self.profile.limits(kind) is not None

    def run(self, kind: str, handler: Handler, envelope: dict[str, Any], context: Context) -> Any:
        limits = self.profile.limits(kind)
        if limits is None:
            raise ValueError(f"{kind} is not a supervised kind")
        memory = reserved_memory(context.engine, context.lease)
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
        session = _Session(process, parent, context, limits, self, memory)
        try:
            return session.serve(self.clock)
        finally:
            session.finish()
            parent.close()
            if session.entry is not None and self.registry is not None:
                self.registry.remove(session.entry)
            if session.reason is not None:
                self._note(context, session.reason)

    def reap(self, engine: Engine) -> int:
        """Decision 8: kill the stage trees left on this host by workers that are gone."""
        reaped = 0
        for entry in self.registry.orphans() if self.registry else ():
            processes = tree(entry.stage)
            if processes:
                _killpg(entry.stage[0], signal.SIGKILL)
                signal_all(processes, signal.SIGKILL)
                reaped += 1
            payload = {"unitId": entry.unit_id, "attemptId": entry.attempt_id}
            record(engine, entry.job_id, "OrphanReaped", payload | {"processes": len(processes)})
            if self.registry:
                self.registry.remove(entry)
        return reaped

    @staticmethod
    def _note(context: Context, reason: str) -> None:
        lease = context.lease
        payload = {"unitId": str(lease.unit_id), "attemptId": str(lease.attempt_id)}
        try:
            record(context.engine, lease.job_id, "StageKilled", payload | {"reason": reason})
        except Exception:  # the event informs; it must never hide the stage's outcome
            LOG.warning("StageKilled not recorded for attempt %s", lease.attempt_id)


class _Session:
    """The worker's side of one supervised stage."""

    def __init__(
        self,
        process: Any,
        conn: Connection,
        context: Context,
        limits: StageLimits,
        supervisor: ProcessSupervisor,
        memory: int | None,
    ) -> None:
        self.process, self.conn, self.context, self.limits = process, conn, context, limits
        self.heartbeat = supervisor.profile.heartbeat_seconds
        self.sample = supervisor.profile.memory_sample_seconds
        self.registry, self.memory = supervisor.registry, memory
        self.ready = self.cancelling = self.done = False
        self.root: Process | None = None
        self.known: set[Process] = set()
        self.entry: Entry | None = None
        self.reason: str | None = None  # why the worker ended the stage, if it did

    def serve(self, clock: Clock) -> Any:
        start = clock()
        deadline, beat, sample = (
            start + self.limits.wall_clock_seconds,
            start + self.heartbeat,
            start,
        )
        while True:
            if self.conn.poll(max(0.0, min(deadline, beat, sample) - clock())):
                try:
                    message = self.conn.recv()
                except (EOFError, OSError):
                    # The child is gone without an outcome (killed, crashed interpreter).
                    raise TaskFailure("transient", "handler_crashed") from None
                if message[0] in OUTCOMES:
                    self.done = True
                    return OUTCOMES[message[0]](message)
                if self._answer(message):
                    # Cancellation seen at a safe point: the handler gets the grace to stop.
                    deadline = min(deadline, clock() + self.limits.grace_seconds)
            now = clock()
            if now >= deadline:
                if self.cancelling:
                    self.reason = "cancel_grace_exceeded"
                    raise Cancelled
                self.reason = "stage_timeout"
                raise TaskFailure("transient", "stage_timeout")
            if now >= beat:
                self._beat()
                beat = now + self.heartbeat
            if now >= sample:
                self._measure()
                sample = now + self.sample

    def _beat(self) -> None:
        """Decision 4: a cancellation seen by the heartbeat ends the stage at once, unless
        the handler already learnt of it at a safe point and is within its grace."""
        try:
            self.context()
        except Cancelled:
            if not self.cancelling:
                self.reason = "cancel_requested"
                raise
        except JobError:
            self.reason = "lease_lost"
            raise

    def _measure(self) -> None:
        """Decision 6: a tree above the memory the governor reserved is killed."""
        if self.root is None:
            return
        processes = tree(self.root)
        self.known |= processes
        if self.memory is not None and resident_bytes(processes) > self.memory:
            self.reason = "resource_exceeded"
            raise TaskFailure("permanent", "resource_exceeded")

    def _answer(self, message: tuple[Any, ...]) -> bool:
        """Serve one Context call of the child; True when it learnt of a cancellation."""
        if message[0] == "ready":
            self._ready()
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

    def _ready(self) -> None:
        self.ready, self.root = True, identity(self.process.pid)
        if self.root is not None and self.registry is not None:
            lease = self.context.lease
            self.entry = self.registry.add(self.root, lease.job_id, lease.unit_id, lease.attempt_id)

    def finish(self) -> None:
        """Whatever the outcome, nothing the stage started outlives it, and the outcome is
        committed only after that (decision 5): SIGTERM to the group and the tree, SIGKILL
        after the grace. Before `ready` the group may not exist, so only the child is
        signalled; the child itself is always killed last, so the join cannot hang."""
        if self.root is not None:
            self.known |= tree(self.root)
        if self.done:
            with contextlib.suppress(OSError):  # the child waits for it after its outcome
                self.conn.send(("bye",))
        self._signal(signal.SIGTERM)
        self.process.join(self.limits.grace_seconds)
        if self.root is not None:
            self.known |= tree(self.root)
        self._signal(signal.SIGKILL)
        if self.process.is_alive():
            self.process.kill()
        self.process.join()

    def _signal(self, number: int) -> None:
        if self.ready:
            _killpg(self.process.pid, number)
        elif self.process.is_alive():
            with contextlib.suppress(ProcessLookupError):
                os.kill(self.process.pid, number)
        signal_all(self.known, number)


def _killpg(group: int, number: int) -> None:
    with contextlib.suppress(ProcessLookupError):  # the group is gone
        os.killpg(group, number)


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
    "save": lambda context, manifest, ref, content: context.save(manifest, ref, content),
    "restore": lambda context, manifest: context.restore(manifest),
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

    def save(self, manifest: Any, ref: str, content_digest: str) -> None:
        self._ask("save", manifest, ref, content_digest)

    def restore(self, manifest: Any) -> str | None:
        value: str | None = self._ask("restore", manifest)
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
    become_subreaper()  # and what leaves the group stays in its tree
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
    with contextlib.suppress(EOFError, OSError):
        conn.recv()  # wait for the worker's bye: it reads the tree before ending the stage
    conn.close()
