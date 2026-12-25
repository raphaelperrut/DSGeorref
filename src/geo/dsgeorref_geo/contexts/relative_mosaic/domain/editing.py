"""What an edit of the anchors changes, told before it is worth anything (EPIC-100 Lote 2,
ADR-076 D7, REQ-ANC-008): the state of the photos before and after, and whether the edit helps.

`contradicts`: the points do not agree with the anchors there were, or one of them is far from
the others of its own photo (a `slip`); such an edit is never accepted, it is corrected.
`helps`: a photo without a file gets a place, or the worst of them is surer. `no_change`:
neither.
"""

from collections.abc import Collection, Mapping, Sequence
from math import cos, hypot, radians
from typing import Any

from .sufficiency import conflicts

METRES = 111_320.0  # to the degree of latitude
SURER = 0.95  # of the doubt there was: less than this is a gain


def moved_m(before: Mapping[str, Any] | None, after: Mapping[str, Any] | None) -> float | None:
    """How far the centre of a photo goes."""
    if before is None or after is None:
        return None
    north = (after["latitude"] - before["latitude"]) * METRES
    east = (after["longitude"] - before["longitude"]) * METRES
    return round(hypot(east * cos(radians(before["latitude"])), north), 1)


def told(components: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The conflicts of the components, by type."""
    rows = []
    for component in components:
        parts = component["parts"]
        for part in parts:
            rows += conflicts(part["anchored_photos"], part["quarantined"], 1)
        rows += conflicts(["any"], [], len(parts))
    return rows


def _new(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> list[Any]:
    known = [(r["type"], tuple(r["photos"])) for r in before]
    return [r for r in after if (r["type"], tuple(r["photos"])) not in known]


def _side(document: Mapping[str, Any], photos: Collection[str]) -> dict[str, Any]:
    """How the photos without a file stand."""
    sure = [s["uncertainty_m"] for s in document["suggestions"] if s["name"] in photos]
    left = [r["name"] for r in document["without_suggestion"] if r["name"] in photos]
    return {"placed": len(sure), "worst_m": max(sure, default=None), "left": left}


def _verdict(before: Mapping[str, Any], after: Mapping[str, Any], wrong: bool) -> str:
    if wrong:
        return "contradicts"
    if after["placed"] != before["placed"]:
        return "helps" if after["placed"] > before["placed"] else "no_change"
    worst, now = before["worst_m"], after["worst_m"]
    surer = worst is not None and now is not None and now <= SURER * worst
    return "helps" if surer else "no_change"


def impact(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    affected: Sequence[Mapping[str, Any]],
    slips: bool,
) -> dict[str, Any]:
    """`before`, `after`: anchored-mosaic documents; `affected`: the components of `after` that
    were solved again."""
    ids = {c["id"] for c in affected}
    photos = {n for c in affected for p in c["parts"] for n in p["photos"]}
    first = {p["name"]: p for p in before["photos"]}
    second = {p["name"]: p for p in after["photos"]}
    fresh = _new(told([c for c in before["components"] if c["id"] in ids]), told(affected))
    sides = _side(before, photos), _side(after, photos)
    rows = []
    for name in sorted(photos):
        old, new = first.get(name), second.get(name)
        rows.append({
            "name": name,
            "before_m": None if old is None else old["uncertainty_m"],
            "after_m": None if new is None else new["uncertainty_m"],
            "moved_m": moved_m(old, new),
        })  # fmt: skip
    return {
        "verdict": _verdict(*sides, wrong=slips or bool(fresh)),
        "affected": sorted(ids),
        "untouched": sorted(c["id"] for c in after["components"] if c["id"] not in ids),
        "missing": {"before": sides[0], "after": sides[1]},
        "new_conflicts": fresh,
        "photos": rows,
    }
