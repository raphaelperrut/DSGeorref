"""EPIC-069 Lote 2: the scheduler's aggregated metrics (REQ-SMO-001, Owner decisions 1-2).

Computed from PostgreSQL when read: what runs and waits now, how long it has waited, and how
the attempts of the window ended and lasted. Only labels from closed sets reach the result;
a kind the resource profile does not declare counts as `other`.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.observability import ObservabilityProfile

Record = dict[str, Any]


class ObservedStore(Protocol):
    def now(self) -> datetime: ...
    def metric_rows(
        self, now: datetime, since: datetime, kinds: list[str], other: str
    ) -> dict[str, list[Record]]: ...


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
