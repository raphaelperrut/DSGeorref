"""EPIC-069: the scheduler's metrics (Lote 2, REQ-SMO-001) and a job's progress with its ETA
(Lote 3, REQ-SMO-002, REQ-BEX-009), from the Owner decisions 1-3 of #233.

Computed from PostgreSQL when read: what runs and waits now, how long it has waited, and how
the attempts of the window ended and lasted. Only labels from closed sets reach the result;
a kind the resource profile does not declare counts as `other`.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.observability import (
    EtaProfile,
    ObservabilityProfile,
    Remaining,
    Sample,
    estimate,
)

Record = dict[str, Any]


class ObservedStore(Protocol):
    def now(self) -> datetime: ...
    def metric_rows(
        self, now: datetime, since: datetime, kinds: list[str], other: str
    ) -> dict[str, list[Record]]: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def progress_rows(self, job_id: Any, now: datetime, since: datetime) -> Record: ...


def _seconds(value: Any) -> float | None:
    return None if value is None else round(float(value), 1)


class SchedulerMetrics:
    def __init__(
        self,
        uow: Callable[[], AbstractContextManager[ObservedStore]],
        resources: ResourceProfile,
        profile: ObservabilityProfile,
    ) -> None:
        self.uow, self.profile = uow, profile
        self.kinds = sorted(resources.kinds)

    def read(self) -> Record:
        """OpenAPI 2.14.0 `SchedulerMetrics`."""
        with self.uow() as store:
            now = store.now()
            since = now - timedelta(seconds=self.profile.window_seconds)
            rows = store.metric_rows(now, since, self.kinds, self.profile.other_kind)
        return {
            "observedAt": now.isoformat(),
            "windowSeconds": self.profile.window_seconds,
            "jobs": [
                {"state": r["state"], "paused": r["paused"], "count": int(r["count"])}
                for r in rows["jobs"]
            ],
            "stages": [
                {
                    "resourceClass": r["resource_class"],
                    "state": r["state"],
                    "count": int(r["count"]),
                }
                for r in rows["stages"]
            ],
            "waiting": [
                {
                    "resourceClass": r["resource_class"],
                    "reason": r["reason"],
                    "stages": int(r["stages"]),
                    "p50Seconds": _seconds(r["p50"]),
                    "p95Seconds": _seconds(r["p95"]),
                    "maxSeconds": _seconds(r["max"]),
                }
                for r in rows["waiting"]
            ],
            "attempts": [
                {
                    "kind": r["kind"],
                    "resourceClass": r["resource_class"],
                    "state": r["state"],
                    "count": int(r["count"]),
                    "p50Seconds": _seconds(r["p50"]),
                    "p95Seconds": _seconds(r["p95"]),
                }
                for r in rows["attempts"]
            ],
        }


class JobProgress:
    def __init__(
        self,
        uow: Callable[[], AbstractContextManager[ObservedStore]],
        profile: EtaProfile,
        slots: int,
    ) -> None:
        self.uow, self.profile, self.slots = uow, profile, slots

    def read(self, job_id: Any) -> Record:
        """OpenAPI 2.15.0 `JobProgress`: progress per stage and the ETA as a range."""
        with self.uow() as store:
            job = store.get("jobs", {"id": job_id})
            if job is None:
                raise JobError("job_not_found")
            now = store.now()
            since = now - timedelta(seconds=self.profile.window_seconds)
            rows = store.progress_rows(job_id, now, since)
        remaining = [
            Remaining(
                r["kind"], None if r["running_seconds"] is None else float(r["running_seconds"])
            )
            for r in rows["remaining"]
        ]
        samples = {
            r["kind"]: Sample(int(r["count"]), float(r["p50"]), float(r["p95"]))
            for r in rows["samples"]
        }
        running = sum(stage.running_seconds is not None for stage in remaining)
        eta = estimate(self.profile, remaining, samples, running, self.slots, bool(job["paused"]))
        hours = self.profile.window_seconds / 3600
        return {
            "jobId": str(job_id),
            "state": job["state"],
            "progress": float(job["progress"]),
            "stages": [
                {
                    "stage": r["stage"],
                    "total": int(r["total"]),
                    "done": int(r["done"]),
                    "running": int(r["running"]),
                    "pending": int(r["pending"]),
                    "blocked": int(r["blocked"]),
                }
                for r in rows["stages"]
            ],
            "throughputPerHour": round(rows["succeeded"] / hours, 2),
            "eta": {
                "state": eta.state,
                "reason": eta.reason,
                "lowSeconds": eta.low_seconds,
                "highSeconds": eta.high_seconds,
                "confidence": eta.confidence,
                "samples": eta.samples,
                "windowSeconds": self.profile.window_seconds,
            },
        }
