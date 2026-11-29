"""EPIC-019 Resource Governor: admission of a stage at its lease (REQ-RES-001, ADR-039).

The engine asks before every lease. The decision runs inside the lease transaction,
under the advisory lock `jobs:governor`, against the reservations of the running
attempts; so two leases never overcommit. Capacity is read from the latest hardware
snapshot (BC-014) and cached for a few seconds; a source that fails gives no capacity,
and no capacity admits nothing.
"""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.governor import (
    Capacity,
    Demand,
    ResourceProfile,
    decide,
)

from . import transitions as tx

Record = dict[str, Any]


class GovernedStore(tx.Store, Protocol):
    def now(self) -> datetime: ...
    def lock_governor(self) -> None: ...
    def reserved(self) -> Record: ...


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

    def admit(self, store: GovernedStore, unit: Record) -> tuple[Demand, str | None]:
        """The demand of the stage, and None to admit it or the reason it waits."""
        need = self.profile.demand(unit["kind"], unit["resource_class"])
        store.lock_governor()
        reserved = Demand(**store.reserved())
        return need, decide(self.profile, self.capacity(), reserved, need, store.now())

    def reserve(
        self, store: GovernedStore, job: Record, unit: Record, now: datetime
    ) -> Record | None:
        """The reservation columns of the attempt, or None after deferring the stage.

        REQ-DIS-002: a deferred stage stays pending with its reason, is offered again
        after defer_seconds and spends no attempt; UnitDeferred marks a new reason."""
        need, reason = self.admit(store, unit)
        if reason is None:
            return need.record()
        store.update(
            "work_units",
            {"id": unit["id"], "revision": unit["revision"]},
            {
                "not_before": tx.offer(store, job, unit, now, self.profile.defer_seconds),
                "wait_reason": reason,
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
