"""Replay of recorded scheduler decisions and their divergences (EPIC-104 Lote 3, REQ-SRP-003).

Each decision is simulated again (domain/jobs/replay.py) and classified:

- `equivalent`: the same inputs give the same decision;
- `code_change`: the same inputs and the same profile give another decision, so the
  scheduling code changed since it was recorded;
- `profile_change`: another resource profile, given on purpose (what-if), gives another
  decision;
- `incomplete_snapshot`: the decision cannot be computed again, because its profile is
  unknown here or the snapshot is malformed.

The report (scheduler-replay/1) orders the decisions by when they were taken and names the
first divergence, the first causal event of a different schedule. It is operational only:
scientific results (geometry, residuals, SGV verdicts) belong to BC-012 (EPIC-037) and are
never read or compared here.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from .governor import ResourceProfile
from .model import JobError
from .replay import Library, Simulated, simulate

REPORT = "scheduler-replay/1"
CLASSES = ("equivalent", "code_change", "profile_change", "incomplete_snapshot")
Record = dict[str, Any]


def classify(
    snapshot: Any, library: Library, instead: ResourceProfile | None = None
) -> tuple[str, Simulated | None]:
    try:
        result = simulate(snapshot, library, instead)
    except JobError:
        return "incomplete_snapshot", None
    if result.agrees is None:
        return "incomplete_snapshot", result
    if result.agrees:
        return "equivalent", result
    if instead is not None and result.kind in ("admission", "deferral"):
        return "profile_change", result
    return "code_change", result


def report(
    snapshots: Sequence[Any],
    library: Library,
    instead: ResourceProfile | None = None,
    what_if: Record | None = None,
) -> Record:
    """The replay of `snapshots`, in the order they were decided. `what_if` names the
    profile given as `instead` (its version and digest)."""
    counts = dict.fromkeys(CLASSES, 0)
    divergences: list[Record] = []
    for index, snapshot in sorted(enumerate(snapshots), key=_when):
        found, result = classify(snapshot, library, instead)
        counts[found] += 1
        if found != "equivalent":
            divergences.append(_divergence(index, snapshot, found, result))
    return {
        "schema": REPORT,
        "scope": "operational",
        "scientificResults": "not_compared",
        "whatIf": what_if,
        "decisions": len(snapshots),
        "counts": counts,
        "firstDivergence": divergences[0] if divergences else None,
        "divergences": divergences,
    }


def _when(entry: tuple[int, Any]) -> tuple[datetime, int]:
    index, snapshot = entry
    try:
        moment = datetime.fromisoformat(snapshot["decidedAt"])
        moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    except (TypeError, KeyError, ValueError):
        moment = datetime.min.replace(tzinfo=UTC)  # malformed: first, never dropped
    return moment, index


def _divergence(index: int, snapshot: Any, found: str, result: Simulated | None) -> Record:
    shown = _mapping(snapshot)
    candidate = _mapping(_mapping(shown.get("input")).get("candidate"))
    return {
        "index": index,
        "kind": shown.get("kind"),
        "decidedAt": shown.get("decidedAt"),
        "unitId": candidate.get("unitId"),
        "classification": found,
        "recorded": None if result is None else result.recorded,
        "computed": None if result is None else result.computed,
    }


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
