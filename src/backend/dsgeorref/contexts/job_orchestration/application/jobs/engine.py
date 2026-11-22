"""Transport-agnostic execution engine over PostgreSQL leases (EPIC-014 Lote 2).

REQ-WORKER-005: a lease lives on the work unit with a fencing token that grows on
every acquisition. Every effect of a running attempt (heartbeat, success, failure,
safe-point stop) is checked against owner, token and expiry in the same transaction;
a worker that lost its lease cannot commit a late effect.
REQ-WORKER-006: failures follow the retry taxonomy; poison work is quarantined.
REQ-WORKER-009: cancellation is observed at safe points through the heartbeat.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    RESOURCE_CLASSES,
    UNIT_TRANSITIONS,
    JobError,
    RetryPolicy,
    task_envelope,
    transition,
)

from . import transitions as tx

Record = dict[str, Any]


class EngineStore(tx.Store, Protocol):
    def next_ready(
        self, classes: Sequence[str], modes: Sequence[str], now: datetime
    ) -> Record | None: ...
    def expired(self, now: datetime, limit: int) -> list[Record]: ...
    def stale_offers(self, before: datetime, limit: int) -> list[Record]: ...


UnitOfWork = Callable[[], AbstractContextManager[EngineStore]]


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    unit_id: UUID
    attempt_id: UUID
    token: int
    owner: str
    expires_at: datetime
    envelope: dict[str, Any]


class Engine:
    def __init__(
        self,
        uow: UnitOfWork,
        owner: str,
        policy: RetryPolicy | None = None,
        lease_seconds: int = 60,
    ) -> None:
        if not owner or type(lease_seconds) is not int or lease_seconds < 1:
            raise JobError("invalid_input")
        self.uow, self.owner = uow, owner
        self.policy, self.lease_seconds = policy or RetryPolicy(), lease_seconds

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
            if not self._claimable(job, unit, now) or store.get("attempts", {"id": attempt_id}):
                return None
            return self._lease(store, job, unit, now, attempt_id)

    def acquire(
        self, classes: Sequence[str] = tuple(RESOURCE_CLASSES), modes: Sequence[str] = ("direct",)
    ) -> Lease | None:
        """Poll for the oldest runnable unit (direct runner); SKIP LOCKED, never waits."""
        with self.uow() as store:
            now = store.now()
            unit = store.next_ready(list(classes), list(modes), now)
            if unit is None:
                return None
            job = tx.locked_job(store, unit["job_id"])
            return self._lease(store, job, unit, now, store.new_id())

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
            return bool(job["cancel_requested"])

    def succeed(self, lease: Lease) -> Record:
        return self._finish(lease, "succeeded", "succeeded", None)

    def fail(self, lease: Lease, failure_class: str, code: str) -> Record:
        if not code:
            raise JobError("invalid_input")
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            target, delay = self.policy.decide(failure_class, unit["attempts"])
            attempt_state = "quarantined" if target == "quarantined" else "failed"
            return self._close(store, job, unit, lease, now, target, attempt_state, code, delay)

    def stop(self, lease: Lease) -> Record:
        """Safe point reached after a cancellation request: the unit ends cancelled."""
        with self.uow() as store:
            job, unit, now = self._fenced(store, lease)
            if not job["cancel_requested"]:
                raise JobError("transition_not_allowed")
            return self._close(store, job, unit, lease, now, "cancelled", "cancelled", None, 0)

    # Recovery -----------------------------------------------------------------------------

    def recover(self, limit: int = 100, redeliver_after: int | None = None) -> dict[str, int]:
        """Expired leases become transient failures; unclaimed offers are offered again."""
        expired = reoffered = 0
        with self.uow() as store:
            now = store.now()
            for unit in store.expired(now, limit):
                job = tx.locked_job(store, unit["job_id"])
                target, delay = self.policy.decide("lease_expired", unit["attempts"])
                lease = self._current(store, unit)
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
        return {"expired": expired, "reoffered": reoffered}

    # Internals ----------------------------------------------------------------------------

    @staticmethod
    def _claimable(job: Record, unit: Record | None, now: datetime) -> bool:
        if unit is None or unit["state"] != "pending" or job["cancel_requested"]:
            return False
        if job["state"] not in {"queued", "running"} or job["execution_mode"] != "worker":
            return False
        return unit["not_before"] is None or unit["not_before"] <= now

    def _lease(
        self, store: EngineStore, job: Record, unit: Record, now: datetime, attempt_id: UUID
    ) -> Lease:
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
                "revision": unit["revision"] + 1,
                "updated_at": now,
            },
        )
        store.insert(
            "attempts",
            {
                "id": attempt_id,
                "work_unit_id": unit["id"],
                "job_id": job["id"],
                "number": number,
                "owner": self.owner,
                "fencing_token": token,
                "state": "running",
                "started_at": now,
            },
        )
        tx.unit_moved(store, job["id"], unit, "running", now)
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
        return Lease(job["id"], unit["id"], attempt_id, token, self.owner, expires, envelope)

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
    ) -> Record:
        if target == "pending" and job["cancel_requested"]:
            # A retry would outlive the cancellation request: the unit ends here.
            target = "cancelled"
        transition(UNIT_TRANSITIONS, unit["state"], target)
        changes: Record = {
            "state": target,
            "lease_owner": None,
            "lease_expires_at": None,
            "failure_code": code if target in {"failed", "quarantined"} else None,
            "revision": unit["revision"] + 1,
            "updated_at": now,
        }
        if target == "pending":
            changes["not_before"] = tx.offer(store, job, {**unit, "state": "pending"}, now, delay)
        store.update(
            "attempts",
            {"id": lease.attempt_id},
            {"state": attempt_state, "failure_code": code, "finished_at": now},
        )
        store.update("work_units", {"id": unit["id"], "revision": unit["revision"]}, changes)
        tx.unit_moved(store, job["id"], unit, target, now)
        return tx.settle(store, job, now)
