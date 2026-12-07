"""Transport-agnostic execution engine over PostgreSQL leases (EPIC-014 Lote 2).

REQ-WORKER-005: a lease lives on the work unit with a fencing token that grows on
every acquisition. Every effect of a running attempt (heartbeat, success, failure,
safe-point stop) is checked against owner, token and expiry in the same transaction;
a worker that lost its lease cannot commit a late effect.
REQ-WORKER-006: failures follow the retry taxonomy; poison work is quarantined.
REQ-WORKER-009: cancellation is observed at safe points through the heartbeat.
REQ-EPIC-016: retries repeat the unit spec with jittered backoff and a budget per run;
checkpoints are reused only when spec and compat digests match; EPIC-066 derives the
compat digest from a declared manifest (domain/jobs/checkpoints.py).
REQ-EPIC-018: a unit that ignores cancellation past the containment timeout is fenced
off and cancelled; results become visible only with the success commit.
REQ-RES-001 (EPIC-019): a stage starts only if the Resource Governor admits it; its demand
is reserved on the attempt and returned when the attempt leaves running.
REQ-SCH-002 (EPIC-018): the success of a stage makes the next stage of its item runnable;
a paused job or item starts nothing, and a cancelled item stops like a cancelled job.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    RESOURCE_CLASSES,
    UNIT_TRANSITIONS,
    JobError,
    RetryPolicy,
    check_ref,
    task_envelope,
    transition,
)

from . import control
from . import transitions as tx
from .checkpointing import Checkpointing
from .decisions import Deciding, record_decision
from .governor import GovernedStore, Governor, placement

Record = dict[str, Any]


class EngineStore(GovernedStore, Protocol):
    def next_ready(
        self, classes: Sequence[str], modes: Sequence[str], now: datetime
    ) -> Record | None: ...
    def expired(self, now: datetime, limit: int) -> list[Record]: ...
    def stale_offers(self, before: datetime, limit: int) -> list[Record]: ...
    def containable(self, before: datetime, limit: int) -> list[Record]: ...
    def latest_checkpoint(self, unit_id: UUID, spec: str, compat: str) -> Record | None: ...
    def latest_declared(self, unit_id: UUID, spec: str) -> Record | None: ...
    def releasable(self, before: datetime, limit: int) -> list[Record]: ...
    def unreleased(self, unit_id: UUID, keep: UUID) -> list[Record]: ...
    def release(self, checkpoint_id: UUID, reason: str, now: datetime) -> bool: ...


UnitOfWork = Callable[[], AbstractContextManager[EngineStore]]
CANDIDATES = 16


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    unit_id: UUID
    attempt_id: UUID
    token: int
    owner: str
    expires_at: datetime
    envelope: dict[str, Any]
    placement: dict[str, Any] = field(default_factory=dict)  # GPU device, CPU fallback


# (failure class the handler gave, code) -> failure class the retry policy decides on.
Classify = Callable[[str, str], str]


class Engine(Checkpointing, Deciding):
    def __init__(
        self,
        uow: UnitOfWork,
        owner: str,
        policy: RetryPolicy | None = None,
        lease_seconds: int = 60,
        cancel_timeout: int = 60,
        governor: Governor | None = None,
        checkpoint_retention: int = 604800,
        policy_ref: Record | None = None,
        classify: Classify | None = None,
    ) -> None:
        timings = (lease_seconds, cancel_timeout, checkpoint_retention)
        if not owner or any(type(v) is not int or v < 1 for v in timings):
            raise JobError("invalid_input")
        self.uow, self.owner, self.governor = uow, owner, governor
        self.policy, self.lease_seconds = policy or RetryPolicy(), lease_seconds
        self.cancel_timeout, self.checkpoint_retention = cancel_timeout, checkpoint_retention
        # The retry policy by version and digest, as snapshots name it (EPIC-104).
        self.policy_ref = policy_ref or {"version": None, "digest": None}
        # EPIC-030 (REQ-EPIC-016): the failure taxonomy decides what may retry by itself.
        self.classify = classify

    # Acquisition --------------------------------------------------------------------------

    def claim(self, envelope: dict[str, Any]) -> Lease | None:
        """Worker mode: claim the unit named by a delivered TaskReady envelope.

        A duplicate or late delivery finds the unit running, finished or not yet
        available and returns None; the transport may simply drop it.
        """
        try:
            job_id, unit_id = UUID(envelope["job_id"]), UUID(envelope["work_unit_id"])
            attempt_id = UUID(envelope["attempt_id"])
        except (KeyError, TypeError, ValueError) as error:
            raise JobError("invalid_input") from error
        with self.uow() as store:
            job = tx.locked_job(store, job_id)
            unit = store.get("work_units", {"id": unit_id, "job_id": job_id}, lock=True)
            now = store.now()
            if unit is None or not control.claimable(store, job, unit, now):
                return None
            if tx.stop_requested(store, job, unit):
                return None
            if store.get("attempts", {"id": attempt_id}):
                return None
            return self._lease(store, job, unit, now, attempt_id)

    def acquire(
        self, classes: Sequence[str] = tuple(RESOURCE_CLASSES), modes: Sequence[str] = ("direct",)
    ) -> Lease | None:
        """Poll for the oldest runnable unit (direct runner); SKIP LOCKED, never waits.

        A unit the governor defers is pushed back; the next candidate is tried, up to
        CANDIDATES per call (EPIC-019)."""
        with self.uow() as store:
            for _ in range(CANDIDATES):
                now = store.now()
                unit = store.next_ready(list(classes), list(modes), now)
                if unit is None:
                    return None
                job = tx.locked_job(store, unit["job_id"])
                lease = self._lease(store, job, unit, now, store.new_id())
                if lease is not None:
                    return lease
        return None

    # Running attempt ----------------------------------------------------------------------

    def heartbeat(self, lease: Lease) -> bool:
        """Extend the lease; returns True when the job asked running work to stop."""
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            store.update(
                "work_units",
                {"id": unit["id"], "revision": unit["revision"]},
                {
                    "lease_expires_at": now + timedelta(seconds=self.lease_seconds),
                    "revision": unit["revision"] + 1,
                    "updated_at": now,
                },
            )
            return tx.stop_requested(store, job, unit)

    def succeed(self, lease: Lease, result_ref: str | None = None) -> Record:
        """Commit success; `result_ref` becomes visible only here (REQ-EPIC-018)."""
        result = None if result_ref is None else check_ref(result_ref)
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            return self._close(
                store, job, unit, lease, now, "succeeded", "succeeded", None, 0, result
            )

    def fail(self, lease: Lease, failure_class: str, code: str) -> Record:
        """A handler's classified failure. With a taxonomy, a failure the handler called
        transient retries only if the taxonomy says its code may: anything else, unknown
        codes included, fails without an automatic retry (fail closed)."""
        if not code:
            raise JobError("invalid_input")
        if self.classify is not None:
            failure_class = self.classify(failure_class, code)
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            target, delay = self._retry(store, job, unit, lease, failure_class, now)
            attempt_state = "quarantined" if target == "quarantined" else "failed"
            return self._close(store, job, unit, lease, now, target, attempt_state, code, delay)

    def stop(self, lease: Lease) -> Record:
        """Safe point reached after a cancellation request: the unit ends cancelled."""
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            if not tx.stop_requested(store, job, unit):
                raise JobError("transition_not_allowed")
            return self._close(store, job, unit, lease, now, "cancelled", "cancelled", None, 0)

    # Recovery -----------------------------------------------------------------------------

    def contain(self, limit: int = 100) -> int:
        """REQ-EPIC-018: cancel units that ignored cancellation past the timeout."""
        contained = 0
        with self.uow() as store:
            now = store.now()
            before = now - timedelta(seconds=self.cancel_timeout)
            for unit in store.containable(before, limit):
                job = tx.locked_job(store, unit["job_id"])
                lease = self._current(store, unit)
                self._close(
                    store, job, unit, lease, now, "cancelled", "cancelled", "cancel_timeout", 0
                )
                contained += 1
        return contained

    def recover(self, limit: int = 100, redeliver_after: int | None = None) -> dict[str, int]:
        """Expired leases become transient failures; unclaimed offers are offered again."""
        expired = reoffered = 0
        with self.uow() as store:
            now = store.now()
            for unit in store.expired(now, limit):
                job = tx.locked_job(store, unit["job_id"])
                lease = self._current(store, unit)
                target, delay = self._retry(store, job, unit, lease, "lease_expired", now)
                self._close(store, job, unit, lease, now, target, "expired", "lease_expired", delay)
                expired += 1
            before = now - timedelta(seconds=redeliver_after or 2 * self.lease_seconds)
            for unit in store.stale_offers(before, limit):
                job = tx.locked_job(store, unit["job_id"])
                store.update(
                    "work_units",
                    {"id": unit["id"], "revision": unit["revision"]},
                    {
                        "not_before": tx.offer(store, job, unit, now),
                        "revision": unit["revision"] + 1,
                        "updated_at": now,
                    },
                )
                reoffered += 1
        # EPIC-066 Lote 3: checkpoints no longer needed are released on the same beat.
        released = self.release_checkpoints(limit)
        return {"expired": expired, "reoffered": reoffered, "released": released}

    # Internals ----------------------------------------------------------------------------

    @staticmethod
    def _run_attempts(unit: Record) -> int:
        return int(unit["attempts"]) - int(unit["retry_base"])

    def _lease(
        self, store: EngineStore, job: Record, unit: Record, now: datetime, attempt_id: UUID
    ) -> Lease | None:
        reserved = self._reserve(store, job, unit, now)
        if reserved is None:
            return None
        reservation, snapshot = reserved
        now = store.now()  # admitted now: after the governor lock, so started_at is exact
        transition(UNIT_TRANSITIONS, unit["state"], "running")
        token, number = unit["lease_token"] + 1, unit["attempts"] + 1
        expires = now + timedelta(seconds=self.lease_seconds)
        store.update(
            "work_units",
            {"id": unit["id"], "revision": unit["revision"]},
            {
                "state": "running",
                "attempts": number,
                "lease_owner": self.owner,
                "lease_token": token,
                "lease_expires_at": expires,
                "wait_reason": None,
                "waiting_since": None,
                "revision": unit["revision"] + 1,
                "updated_at": now,
            },
        )
        store.insert(
            "attempts",
            reservation
            | {
                "id": attempt_id,
                "work_unit_id": unit["id"],
                "job_id": job["id"],
                "number": number,
                "owner": self.owner,
                "fencing_token": token,
                "state": "running",
                "started_at": now,
                "priority": job.get("priority", "normal"),  # effective priority (EPIC-068)
            },
        )
        if snapshot is not None:  # EPIC-104: what the governor saw when it admitted
            record_decision(store, job, unit, attempt_id, snapshot, "admitted", now)
        tx.unit_moved(store, job["id"], unit, "running", now, (attempt_id, number))
        tx.start_item(store, job, unit, now)
        if job["state"] == "queued":
            tx.move(store, job, "running", now)
        envelope = task_envelope(
            task_id=unit["id"],
            job_id=job["id"],
            work_unit_id=unit["id"],
            attempt_id=attempt_id,
            kind=unit["kind"],
            payload_ref=unit["payload_ref"],
            idempotency_key=f"unit-{unit['id']}-try-{number}",
            resource_class=unit["resource_class"],
        )
        where = placement(reservation)
        return Lease(job["id"], unit["id"], attempt_id, token, self.owner, expires, envelope, where)

    def _fenced(self, store: EngineStore, lease: Lease) -> tuple[Record, Record, datetime]:
        # Global lock order (lock-and-queue policy): job, attempt, work unit.
        job = tx.locked_job(store, lease.job_id)
        store.get("attempts", {"id": lease.attempt_id}, lock=True)
        unit = store.get("work_units", {"id": lease.unit_id, "job_id": lease.job_id}, lock=True)
        now = store.now()
        if (
            unit is None
            or unit["state"] != "running"
            or unit["lease_token"] != lease.token
            or unit["lease_owner"] != lease.owner
            or unit["lease_expires_at"] <= now
        ):
            raise JobError("lease_lost")
        return job, unit, now

    def _current(self, store: EngineStore, unit: Record) -> Lease:
        attempt = store.get(
            "attempts", {"work_unit_id": unit["id"], "fencing_token": unit["lease_token"]}
        )
        if attempt is None:
            raise JobError("authority_unavailable")
        return Lease(
            unit["job_id"],
            unit["id"],
            attempt["id"],
            unit["lease_token"],
            unit["lease_owner"],
            unit["lease_expires_at"],
            {},
        )

    @staticmethod
    def _release_next(store: EngineStore, job: Record, unit: Record, now: datetime) -> None:
        """After a stage succeeded, the next stage of its item becomes runnable (REQ-SCH-002)."""
        following = store.get(
            "work_units", {"item_id": unit["item_id"], "stage": unit["stage"] + 1}, lock=True
        )
        if following is not None and following["state"] == "blocked":
            tx.release(store, job, following, now)

    def _finish(self, lease: Lease, target: str, attempt_state: str, code: str | None) -> Record:
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            return self._close(store, job, unit, lease, now, target, attempt_state, code, 0)

    def _close(
        self,
        store: EngineStore,
        job: Record,
        unit: Record,
        lease: Lease,
        now: datetime,
        target: str,
        attempt_state: str,
        code: str | None,
        delay: int,
        result_ref: str | None = None,
    ) -> Record:
        if target == "pending" and tx.stop_requested(store, job, unit):
            target = "cancelled"  # a retry would outlive the cancellation request
        transition(UNIT_TRANSITIONS, unit["state"], target)
        changes: Record = {
            "state": target,
            "lease_owner": None,
            "lease_expires_at": None,
            "failure_code": code if target in {"failed", "quarantined"} else None,
            "revision": unit["revision"] + 1,
            "updated_at": now,
        }
        if target == "succeeded" and result_ref is not None:
            changes["result_ref"] = result_ref
        if target == "pending":
            changes["not_before"] = tx.offer(store, job, {**unit, "state": "pending"}, now, delay)
        store.update(
            "attempts",
            {"id": lease.attempt_id},
            {"state": attempt_state, "failure_code": code, "finished_at": now},
        )
        store.update("work_units", {"id": unit["id"], "revision": unit["revision"]}, changes)
        number = int(unit["attempts"])
        tx.unit_moved(store, job["id"], unit, target, now, (lease.attempt_id, number))
        if target == "succeeded":
            self._release_next(store, job, unit, now)
        if self.governor is not None:  # the reservation is back: wake who waited for it
            self.governor.wake(store, now)
        return tx.settle(store, job, now)
