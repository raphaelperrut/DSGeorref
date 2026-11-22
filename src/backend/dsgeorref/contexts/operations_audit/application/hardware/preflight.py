"""Hardware preflight (STORY-0512): capture, decide every profile, record both together.

The recorded row is the evidence of what the instance could run at that moment;
the Resource Governor (#178) consumes the same profiles and budgets later.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from dsgeorref.contexts.operations_audit.domain.hardware.model import (
    Catalog,
    Snapshot,
    eligibility,
)


class Probe(Protocol):
    def capture(self) -> Snapshot: ...


class SnapshotStore(Protocol):
    def record(
        self, snapshot: Snapshot, decisions: list[dict[str, Any]], version: str, ready: bool
    ) -> dict[str, Any]: ...

    def latest(self) -> dict[str, Any] | None: ...


class Preflight:
    def __init__(self, probe: Probe, catalog: Catalog, store: SnapshotStore) -> None:
        self.probe, self.catalog, self.store = probe, catalog, store

    def run(self) -> dict[str, Any]:
        snapshot = self.probe.capture()
        decisions = eligibility(self.catalog, snapshot)
        baseline = next(d for d in decisions if d["profileId"] == self.catalog.baseline)
        row = self.store.record(snapshot, decisions, self.catalog.version, baseline["available"])
        return report(row)

    def latest(self) -> dict[str, Any] | None:
        row = self.store.latest()
        return None if row is None else report(row)

    def current(self, max_age_seconds: int) -> dict[str, Any]:
        """The latest report if it is recent enough, otherwise a new preflight."""
        row = self.store.latest()
        if row is not None and datetime.now(UTC) - row["recorded_at"] < timedelta(
            seconds=max_age_seconds
        ):
            return report(row)
        return self.run()


def report(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "snapshotId": str(row["id"]),
        "recordedAt": row["recorded_at"].isoformat(),
        "profilesVersion": row["profiles_version"],
        # REQ-HW-001: the CPU baseline decides whether this instance can run at all.
        "ready": row["baseline_available"],
        "resources": row["resources"],
        "profiles": row["eligibility"],
    }
