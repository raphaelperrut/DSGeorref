"""Scheduler snapshots in jobs.scheduler_decisions (EPIC-104 Lote 1, REQ-SRP-001, jobs_v16).

One append-only row per decision worth replaying: each admission (bound to the attempt it
opened), each deferral whose reason changed (as UnitDeferred) and each retry decision when
an attempt ends by failure or lost lease. The snapshot is scheduler-snapshot/1
(domain/jobs/scheduling.py); `outcome` repeats its verdict for queries: `admitted`, the
wait reason, or the retry target.
"""

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import retry_snapshot

from . import transitions as tx

if TYPE_CHECKING:
    from .engine import EngineStore, Lease
    from .governor import Governor

Record = dict[str, Any]


def decision_context(job: Record, unit: Record, owner: str | None, profiles: Record) -> Record:
    """What a snapshot says besides the decision: the profiles, the plan and the runner."""
    return {
        "profiles": profiles,
        "plan": {
            "planId": str(job.get("plan_id")),
            "planVersion": job.get("plan_version"),
            "specDigest": unit.get("spec_digest"),
        },
        "runner": {"owner": owner, "executionMode": job.get("execution_mode")},
    }


def record_decision(
    store: tx.Store,
    job: Record,
    unit: Record,
    attempt_id: UUID | None,
    snapshot: Record,
    outcome: str,
    now: datetime,
) -> None:
    store.insert(
        "scheduler_decisions",
        {
            "id": store.new_id(),
            "job_id": job["id"],
            "work_unit_id": unit["id"],
            "attempt_id": attempt_id,
            "kind": snapshot["kind"],
            "outcome": outcome,
            "snapshot": snapshot,
            "decided_at": now,
        },
    )


class Deciding:
    """The Engine's recorded decisions (mixed in): the governor's reservation with its
    admission snapshot, and the retry policy's decision when an attempt ends."""

    owner: str
    governor: "Governor | None"
    policy: RetryPolicy
    policy_ref: Record
    _run_attempts: Callable[[Record], int]

    def _reserve(
        self, store: "EngineStore", job: Record, unit: Record, now: datetime
    ) -> tuple[Record, Record | None] | None:
        """The reservation and its admission snapshot, or None after a deferral; without a
        governor (tests), everything is admitted and nothing is recorded."""
        if self.governor is None:
            return {}, None
        return self.governor.reserve(store, job, unit, now, self.owner)

    def _retry(
        self,
        store: "EngineStore",
        job: Record,
        unit: Record,
        lease: "Lease",
        failure: str,
        now: datetime,
    ) -> tuple[str, int]:
        """The retry policy's decision for an attempt that ended, recorded (EPIC-104)."""
        attempts = self._run_attempts(unit)
        target, delay = self.policy.decide(failure, attempts)
        context = decision_context(job, unit, self.owner, {"retry": self.policy_ref})
        snapshot = retry_snapshot(failure, attempts, target, delay, now, context)
        record_decision(store, job, unit, lease.attempt_id, snapshot, target, now)
        return target, delay
