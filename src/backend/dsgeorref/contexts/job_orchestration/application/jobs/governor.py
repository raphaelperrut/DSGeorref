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

from dsgeorref.contexts.job_orchestration.domain.jobs.devices import fallback_due, place
from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import (
    Candidate,
    Circuit,
    Contention,
    Quota,
    Waiting,
    arbitrate,
    circuit_open,
)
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
    def held(self, job_id: Any, project_id: Any) -> dict[str, Record]: ...
    def waiting(self, fresh_after: datetime, limit: int = 200) -> list[Record]: ...
    def circuit(self, kind: str, since: datetime) -> Record: ...
    def quota(self, project_id: Any) -> Record: ...
    def devices(self) -> dict[int, int]: ...
    def reserved(self) -> Record: ...
    def overview(self, fresh_after: datetime, since: datetime) -> Record: ...
    def deferred(self, now: datetime, limit: int) -> list[Record]: ...


# The latest ResourceSnapshot row ({"recorded_at", "resources"}), or None.
CapacitySource = Callable[[], Record | None]


QUEUE_SHOWN = 50  # GET /admin/governor shows at most this many waiting stages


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

    def admit(
        self, store: GovernedStore, job: Record, unit: Record, as_class: str | None = None
    ) -> tuple[Demand, str | None]:
        """The demand of the stage, and None to admit it or the reason it waits.

        `as_class` asks for the stage as if it were of that class (the CPU fallback)."""
        resource_class = as_class or unit["resource_class"]
        if as_class is None:
            need = self.profile.demand(unit["kind"], resource_class)
        else:
            need = self.profile.classes[as_class]
        store.lock_governor()
        now = store.now()
        view = self.contention(store, job, unit, now)
        since = unit.get("waiting_since")
        priority = job.get("priority", "normal")
        who = Candidate(unit["id"], job["id"], job["project_id"], resource_class, since, priority)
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
                row.get("priority", "normal"),
            )
            for row in store.waiting(fresh)
        ]
        row = store.circuit(unit["kind"], now - timedelta(seconds=fairness.circuit_window_seconds))
        circuit = Circuit(int(row["failures"]), row["last_failure"], int(row["running"]))
        limits = store.quota(job["project_id"])
        share = None if limits["share"] is None else float(limits["share"])
        return Contention(
            Demand(**held["total"]),
            Demand(**held["project"]),
            Demand(**held["job"]),
            waiting,
            circuit,
            Quota(share, limits["max_stages"]),
            int(limits["stages"]),
        )

    def reserve(
        self, store: GovernedStore, job: Record, unit: Record, now: datetime
    ) -> Record | None:
        """The reservation columns of the attempt, or None after deferring the stage.

        REQ-DIS-002: a deferred stage stays pending with its reason, is offered again
        after defer_seconds and spends no attempt; UnitDeferred marks a new reason.
        Lote 3: VRAM is placed on one device (gpu_device); a gpu stage no device can
        take may fall back to CPU, recorded on the attempt and as UnitFellBack."""
        need, reason = self.admit(store, job, unit)
        device = None
        if reason is None and need.vram_bytes:
            capacity = self.capacity()
            device = None if capacity is None else place(capacity, store.devices(), need.vram_bytes)
            reason = "vram" if device is None else None
        if reason is None:
            return need.record() | {"gpu_device": device}
        if fallback_due(self.profile, self.capacity(), unit, reason, now):
            target = self.profile.fallback.to
            cpu, fallback_reason = self.admit(store, job, unit, as_class=target)
            if fallback_reason is None:
                payload = {"unitId": str(unit["id"]), "from": "gpu", "to": target, "reason": reason}
                tx.event(store, job["id"], "UnitFellBack", payload, now)
                return cpu.record() | {"fallback": "cpu"}
            reason = fallback_reason
        self._defer(store, job, unit, now, reason)
        return None

    def wake(self, store: GovernedStore, now: datetime) -> None:
        """A reservation was returned: the oldest stages waiting for capacity are offered
        again now instead of after defer_seconds (they still pass admission)."""
        for unit in store.deferred(now, self.profile.wake):
            job = {"id": unit["job_id"], "execution_mode": unit["job_mode"]}
            store.update(
                "work_units",
                {"id": unit["id"], "revision": unit["revision"]},
                {
                    "not_before": tx.offer(store, job | {"paused": unit["job_paused"]}, unit, now),
                    "revision": unit["revision"] + 1,
                    "updated_at": now,
                },
            )

    def _defer(
        self, store: GovernedStore, job: Record, unit: Record, now: datetime, reason: str
    ) -> None:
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

    def state(self, store: GovernedStore) -> Record:
        """OpenAPI 2.11.0 `GovernorState`: what the machine has, holds and who waits for what,
        with the queue of waiting stages by effective aging (EPIC-068)."""
        now, fairness = store.now(), self.profile.fairness
        fresh = now - timedelta(seconds=fairness.fresh_defers * self.profile.defer_seconds)
        since = now - timedelta(seconds=fairness.circuit_window_seconds)
        overview, devices, capacity = store.overview(fresh, since), store.devices(), self.capacity()
        freshness = decide(self.profile, capacity, Demand(), Demand(), now)
        circuits = [
            {
                "kind": row["kind"],
                "failures": int(row["failures"]),
                "lastFailureAt": row["last_failure"].isoformat(),
            }
            for row in overview["kinds"]
            if circuit_open(
                fairness,
                Circuit(int(row["failures"]), row["last_failure"], int(row["running"])),
                now,
            )
        ]
        return {
            "observedAt": now.isoformat(),
            "capacity": {
                "state": {None: "fresh", "capacity_stale": "stale"}.get(freshness, "unknown"),
                "recordedAt": None if capacity is None else capacity.recorded_at.isoformat(),
                "budget": None if capacity is None else resources(capacity.budget),
                "devices": [
                    {"index": index, "vramBytes": vram, "reservedVramBytes": devices.get(index, 0)}
                    for index, vram in (capacity.devices if capacity else ())
                ],
            },
            "reserved": resources(Demand(**store.reserved())),
            "running": overview["running"],
            "waiting": [
                {"reason": row["wait_reason"], "stages": int(row["stages"])}
                for row in overview["waiting"]
            ],
            "openCircuits": circuits,
            "queue": self._queue(store, fresh, now),
        }

    def _queue(self, store: GovernedStore, fresh: datetime, now: datetime) -> list[Record]:
        """The waiting stages, the most aged first: aging is waiting seconds times the class
        weight times the job's priority factor (EPIC-068), so this is the order in which the
        starvation guard protects them."""
        fairness, rows = self.profile.fairness, store.waiting(fresh)
        queue = [
            {
                "unitId": str(row["id"]),
                "jobId": str(row["job_id"]),
                "kind": row["kind"],
                "resourceClass": row["resource_class"],
                "priority": row["priority"],
                "waitReason": row["wait_reason"],
                "waitingSeconds": round((now - row["waiting_since"]).total_seconds(), 1),
                "effectiveAging": round(
                    fairness.age(row["resource_class"], row["waiting_since"], now, row["priority"]),
                    1,
                ),
            }
            for row in rows
            if row["waiting_since"] is not None
        ]
        queue.sort(key=lambda stage: (-stage["effectiveAging"], stage["unitId"]))
        return queue[:QUEUE_SHOWN]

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


def placement(reservation: Record) -> Record:
    """What the handler may read about where its stage runs (Context.placement)."""
    return {"gpuDevice": reservation.get("gpu_device"), "fallback": reservation.get("fallback")}


def resources(demand: Demand) -> Record:
    return {
        "memoryBytes": demand.memory_bytes,
        "cpuMillicores": demand.cpu_millicores,
        "tempDiskBytes": demand.temp_disk_bytes,
        "vramBytes": demand.vram_bytes,
    }
