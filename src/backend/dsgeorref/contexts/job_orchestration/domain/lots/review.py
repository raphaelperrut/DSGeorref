"""What a person may decide about the photos of a finished lot (EPIC-035, EPIC-064, ADR-086).

The verifier (SGV) leaves a photo for review when every hard gate passed and some measure is
between what it accepts and what it rejects. Only that photo has a decision, one at a time; the
verdict itself never changes. The queue tells why each one is there, and the ones nearest to
being rejected come first.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from .model import LotError

APPROVED, REFUSED = "approved", "refused"
DECISIONS = (APPROVED, REFUSED)
# What each measure of the verifier means to who looks at the photo over the image.
DOUBTS = {
    "inlier_ratio": "few_points",
    "coverage_hull": "uneven", "coverage_cells": "uneven", "max_leverage": "uneven",
    "transfer_error_p50_m": "loose", "transfer_error_p95_m": "loose",
    "transfer_error_p95_px": "loose", "loo_max_shift_m": "loose",
}  # fmt: skip
BENT = "bent"  # any other: the shape the photo took on the ground


def reviewable(verdict: Any) -> bool:
    """A hard gate that failed is nobody's to pass, whatever the verdict says."""
    if not isinstance(verdict, Mapping) or verdict.get("verdict") != "reviewable":
        return False
    gates = verdict.get("hard_gates")
    return isinstance(gates, list) and bool(gates) and all(g.get("passed") is True for g in gates)


def _far(gate: Mapping[str, Any]) -> float:
    """How far a measure went from what is accepted (0) to what is rejected (1)."""
    accept, reject = float(gate["accept"]), float(gate["reject"])
    return min(max((float(gate["value"]) - accept) / (reject - accept), 0.0), 1.0)


def doubts(verdict: Mapping[str, Any], neighbours_m: float | None, most_m: float) -> dict[str, Any]:
    """Why a person is asked, the strongest reason first, and how near to a rejection it is."""
    found: dict[str, float] = {}
    for gate in verdict["review_gates"]:
        if gate["outcome"] != "accept":
            code = DOUBTS.get(gate["name"], BENT)
            found[code] = max(found.get(code, 0.0), _far(gate))
    if neighbours_m is not None and neighbours_m > most_m:
        found["far_from_neighbours"] = min(neighbours_m / most_m - 1.0, 1.0)
    reasons = sorted(found, key=lambda code: (-found[code], code))
    return {"doubts": reasons, "urgency": round(max(found.values(), default=0.0), 3)}


def queue(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The nearest to a rejection first; the same lot always gives the same order."""
    return sorted((dict(r) for r in rows), key=lambda r: (-r["urgency"], r["name"]))


def leaning(
    refused: Mapping[str, Sequence[float]], placed: Mapping[str, Sequence[float]]
) -> dict[str, list[str]]:
    """The photos placed by the ones beside them that may have leaned on a refused one: photo ->
    the refused ones whose ground (west, south, east, north) touches its own."""
    found = {}
    for name, (west, south, east, north) in placed.items():
        near = [other for other, (w, s, e, n) in refused.items()
                if other != name and w < east and e > west and s < north and n > south]  # fmt: skip
        if near:
            found[name] = sorted(near)
    return found


def allowed(decision: Any, verdict: Any, seen: int | None, last: int | None) -> str:
    """`seen`: the last decision on this photo the person had on the screen."""
    if decision not in DECISIONS:
        raise LotError("invalid_input", "decision")
    if not reviewable(verdict):
        raise LotError("not_reviewable")
    if seen != last:
        raise LotError("review_changed")
    return str(decision)
