"""EPIC-069 Lote 4: the scheduler's SLOs, evaluated when read (REQ-SMO-003, Owner decision 4).

Counts per class (per kind label for breakers) with the worst duration; no job or stage id.
A breaker is judged as the Resource Governor judges it (fairness.circuit_open).
"""

from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import Circuit, circuit_open
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.slos import SloProfile, Violation

Record = dict[str, Any]


class SloStore(Protocol):
    def now(self) -> datetime: ...
    def slo_rows(self, now: datetime, limits: Record) -> Record: ...
    def streaks(self, kinds: list[str]) -> dict[str, datetime]: ...


class SchedulerSlos:
    def __init__(
        self,
        uow: Callable[[], AbstractContextManager[SloStore]],
        resources: ResourceProfile,
        profile: SloProfile,
        other_kind: str,
    ) -> None:
        self.uow, self.resources, self.profile, self.other = uow, resources, profile, other_kind

    def read(self) -> Record:
        """OpenAPI 2.16.0 `SchedulerSlos`."""
        profile, fairness = self.profile, self.resources.fairness
        classes = sorted(profile.wait_seconds)
        limits = {
            "waits": {
                "classes": classes,
                "wait": [float(profile.wait_seconds[c]) for c in classes],
                "starve": [float(profile.starvation_seconds[c]) for c in classes],
            },
            "stalled": float(profile.stalled_job_seconds),
            "stuck": float(profile.stuck_lease_seconds),
        }
        with self.uow() as store:
            now = store.now()
            limits["circuit_since"] = now - timedelta(seconds=fairness.circuit_window_seconds)
            rows = store.slo_rows(now, limits)
            open_kinds = [
                row["kind"]
                for row in rows["lost"]
                if circuit_open(
                    fairness,
                    Circuit(int(row["failures"]), row["last_failure"], int(row["running"])),
                    now,
                )
            ]
            streaks = store.streaks(open_kinds)
        violations = [
            *self._waits(rows["waits"]),
            *self._stalled(rows["stalled"]),
            *(
                Violation("stuck_lease", int(r["count"]), float(r["worst"]), r["resource_class"])
                for r in rows["stuck"]
            ),
            *self._breakers(streaks, now),
        ]
        return {
            "observedAt": now.isoformat(),
            "state": "violated" if violations else "ok",
            "objectives": profile.objectives(),
            "violations": [violation.view() for violation in violations],
        }

    @staticmethod
    def _waits(rows: list[Record]) -> list[Violation]:
        found = []
        for row in rows:
            if row["wait_count"]:
                found.append(
                    Violation(
                        "wait",
                        int(row["wait_count"]),
                        float(row["wait_worst"]),
                        row["resource_class"],
                    )
                )
            if row["starve_count"]:
                found.append(
                    Violation(
                        "starvation",
                        int(row["starve_count"]),
                        float(row["starve_worst"]),
                        row["resource_class"],
                    )
                )
        return found

    @staticmethod
    def _stalled(row: Record | None) -> list[Violation]:
        if row is None or not row["count"]:
            return []
        return [Violation("stalled_job", int(row["count"]), float(row["worst"]))]

    def _breakers(self, streaks: dict[str, datetime], now: datetime) -> list[Violation]:
        """Kinds open for breaker_seconds without a success, grouped by their label."""
        worst: dict[str, list[float]] = defaultdict(list)
        for kind, since in streaks.items():
            seconds = (now - since).total_seconds()
            if seconds >= self.profile.breaker_seconds:
                label = kind if kind in self.resources.kinds else self.other
                worst[label].append(seconds)
        return [
            Violation("breaker", len(values), max(values), None, label)
            for label, values in sorted(worst.items())
        ]
