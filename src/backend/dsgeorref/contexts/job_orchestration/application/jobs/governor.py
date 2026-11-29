"""EPIC-019 Resource Governor: admission of a stage at its lease (REQ-RES-001, ADR-039).

Lote 2 (REQ-SCH-001/003/004): the decision also weighs who else waits, under the same
lock: circuit breaker per kind, project and job shares, interactive reserve and aging.

The engine asks before every lease. The decision runs inside the lease transaction,
under the advisory lock `jobs:governor`, against the reservations of the running
attempts; so two leases never overcommit. Capacity is read from the latest hardware
snapshot (BC-014) and cached for a few seconds; a source that fails gives no capacity,
and no capacity admits nothing.
"""

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import (
    Candidate,
    Circuit,
    Contention,
    Waiting,
    arbitrate,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import (
    Capacity,
    Demand,
    ResourceProfile,
)

from . import transitions as tx

Record = dict[str, Any]


class GovernedStore(tx.Store, Protocol):
    def now(self) -> datetime: ...
    def lock_governor(self) -> None: ...
    def held(self, job_id: Any, project_id: Any) -> dict[str, Record]: ...
    def waiting(self, fresh_after: datetime, limit: int = 200) -> list[Record]: ...
    def circuit(self, kind: str, since: datetime) -> Record: ...


# The latest ResourceSnapshot row ({"recorded_at", "resources"}), or None.
CapacitySource = Callable[[], Record | None]


class Governor:
    def __init__(
        self,
        profile: ResourceProfile,
        source: CapacitySource,
        cache_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.profile, self.source, self.cache_seconds, self.clock = (
            profile,
            source,
            cache_seconds,
            clock,
        )
        self._cached: tuple[float, Capacity | None] | None = None

    def admit(self, store: GovernedStore, job: Record, unit: Record) -> tuple[Demand, str | None]:
        """The demand of the stage, and None to admit it or the reason it waits."""
        need = self.profile.demand(unit["kind"], unit["resource_class"])
        store.lock_governor()
        now = store.now()
        view = self.contention(store, job, unit, now)
        who = Candidate(
            unit["id"],
            job["id"],
            job["project_id"],
            unit["resource_class"],
            unit.get("waiting_since"),
        )
        return need, arbitrate(self.profile, self.capacity(), view, need, who, now)

    def contention(
        self, store: GovernedStore, job: Record, unit: Record, now: datetime
    ) -> Contention:
        fairness = self.profile.fairness
        held = store.held(job["id"], job["project_id"])
        fresh = now - timedelta(seconds=fairness.fresh_defers * self.profile.defer_seconds)
        waiting = [
            Waiting(
                row["id"],
                row["job_id"],
                row["project_id"],
                row["resource_class"],
                self.profile.demand(row["kind"], row["resource_class"]),
                row["waiting_since"],
                row["wait_reason"],
            )
            for row in store.waiting(fresh)
        ]
        row = store.circuit(unit["kind"], now - timedelta(seconds=fairness.circuit_window_seconds))
        circuit = Circuit(int(row["failures"]), row["last_failure"], int(row["running"]))
        return Contention(
            Demand(**held["total"]),
            Demand(**held["project"]),
            Demand(**held["job"]),
            waiting,
            circuit,
        )

    def reserve(
        self, store: GovernedStore, job: Record, unit: Record, now: datetime
    ) -> Record | None:
        """The reservation columns of the attempt, or None after deferring the stage.

        REQ-DIS-002: a deferred stage stays pending with its reason, is offered again
        after defer_seconds and spends no attempt; UnitDeferred marks a new reason."""
        need, reason = self.admit(store, job, unit)
        if reason is None:
            return need.record()
        store.update(
            "work_units",
            {"id": unit["id"], "revision": unit["revision"]},
            {
                "not_before": tx.offer(store, job, unit, now, self.profile.defer_seconds),
                "wait_reason": reason,
                "waiting_since": unit.get("waiting_since") or now,
                "revision": unit["revision"] + 1,
                "updated_at": now,
            },
        )
        if unit.get("wait_reason") != reason:
            payload = {"unitId": str(unit["id"]), "reason": reason}
            tx.event(store, job["id"], "UnitDeferred", payload, now)
        return None

    def capacity(self) -> Capacity | None:
        now = self.clock()
        if self._cached is not None and now - self._cached[0] < self.cache_seconds:
            return self._cached[1]
        try:
            row = self.source()
            capacity = (
                None if row is None else self.profile.capacity(row["recorded_at"], row["resources"])
            )
        except Exception:
            capacity = None
        self._cached = (now, capacity)
        return capacity
