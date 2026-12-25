"""Whether the anchors of a part of a mosaic are enough, and what to say of the ones that
contradict each other (EPIC-100 Lote 1, ADR-076 D6, REQ-ANC-006, REQ-ANC-007).

How many anchors there are is not the question. Four things are, and all of them count:

- `uncertainty`: how far the worst photo still without a file may be off. It is what the
  adjustment itself says, so it believes in the anchors and in the overlaps;
- `coverage`: how many overlaps away from an anchored photo the farthest of them is. An overlap
  a little wrong goes on along the strip, and the uncertainty does not see it;
- `conditioning`: how much of the length of the part lies between its anchors. Close together
  they say where they are, and little of how the rest turns;
- `diversity`: how many photos hold it. With two that contradict each other nobody knows which
  is wrong; with three, one does not fool the others.

Another anchor is worth asking for while one of them fails and it takes away at least `min_gain`
of the doubt. Then it stops, enough or not.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import hypot
from typing import Any

from .graph import Edge
from .profile import MosaicError

PROFILE_VERSION = "1.0.0"
LIMITS = {
    "goal_m": (1.0, 5000.0),
    "max_hops": (1, 100),
    "min_span": (0.0, 1.0),
    "min_photos": (1, 20),
    "min_gain": (0.0, 1.0),
    "max_new": (1, 20),
}
WHOLE = ("max_hops", "min_photos", "max_new")
Point = tuple[float, float]


def parse_sufficiency_profile(document: Any) -> dict[str, Any]:
    where, keys = "perfil da suficiência", {"schema_version", "profile_id", *LIMITS}
    if not keys <= set(document) or set(document) - keys - {"provisional", "note"}:
        raise MosaicError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != PROFILE_VERSION:
        raise MosaicError(f"{where}: schema_version deve ser {PROFILE_VERSION}")
    for name, (low, high) in LIMITS.items():
        value = document[name]
        kinds = int if name in WHOLE else (int, float)
        if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
            raise MosaicError(f"{where}: {name} entre {low} e {high}")
    return dict(document)


@dataclass(frozen=True)
class Standing:
    """A part as it is, or as it would be with some more anchors."""

    centres: Mapping[str, Point]  # any one frame
    held: Sequence[str]
    missing: Sequence[str]  # the photos to place
    worst_m: float | None  # None: nothing says where the part is


def hops(photos: Iterable[str], edges: Iterable[Edge], held: Iterable[str]) -> dict[str, int]:
    """How many overlaps each photo is from the nearest of `held`."""
    beside: dict[str, set[str]] = {n: set() for n in photos}
    for edge in edges:
        if edge.a in beside and edge.b in beside:
            beside[edge.a].add(edge.b)
            beside[edge.b].add(edge.a)
    far = {n: 0 for n in held if n in beside}
    todo = sorted(far)
    for name in todo:  # grows as it goes
        for other in sorted(beside[name] - set(far)):
            far[other] = far[name] + 1
            todo.append(other)
    return far


def _length(points: Sequence[Point]) -> float:
    return max((hypot(a[0] - b[0], a[1] - b[1]) for a in points for b in points), default=0.0)


def span(standing: Standing) -> float:
    whole = _length(list(standing.centres.values()))
    held = _length([standing.centres[n] for n in standing.held])
    return held / whole if whole else 1.0


def criteria(
    standing: Standing, edges: Sequence[Edge], profile: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The four, each with its value, its limit and whether it passes. A part of few photos is
    never asked to have them all anchored: something must be left to place."""
    count = len(standing.centres)
    far = hops(standing.centres, edges, standing.held)
    farthest = max((far.get(n, count) for n in standing.missing), default=0)
    needed = min(int(profile["min_photos"]), max(1, count - 1))
    lies = round(span(standing), 3)
    wide = float(profile["min_span"]) if needed > 1 else 0.0
    worst = standing.worst_m
    return [
        {"name": "uncertainty", "value": None if worst is None else round(worst, 1),
         "limit": profile["goal_m"], "ok": worst is not None and worst <= profile["goal_m"]},
        {"name": "coverage", "value": farthest if standing.held else None,
         "limit": profile["max_hops"],
         "ok": bool(standing.held) and farthest <= profile["max_hops"]},
        {"name": "conditioning", "value": lies, "limit": wide,
         "ok": bool(standing.held) and lies >= wide},
        {"name": "diversity", "value": len(standing.held), "limit": needed,
         "ok": len(standing.held) >= needed},
    ]  # fmt: skip


def worth_it(rows: Sequence[Mapping[str, Any]], gain: float, least: float) -> bool:
    """Whether one more anchor is worth the work: it takes away enough of the doubt, or the
    doubt is small but what it rests on is not sound."""
    return gain >= least or any(not r["ok"] for r in rows if r["name"] != "uncertainty")


def conflicts(
    anchored: Sequence[str], aside: Sequence[Mapping[str, Any]], parts: int
) -> list[dict[str, Any]]:
    """What contradicts what, by type, never averaged away: `outlier`, a photo the rest agrees
    against; `tie`, as many against as for, so none of them is used; `split`, the mosaic itself
    was cut because both sides agreed with themselves."""
    rows: list[dict[str, Any]] = []
    if aside and anchored:
        rows += [{"type": "outlier", "photos": [r["photo"]], "sigmas": r["sigmas"]} for r in aside]
    elif aside:
        worst = max(float(r["sigmas"]) for r in aside)
        rows.append({"type": "tie", "photos": [r["photo"] for r in aside], "sigmas": worst})
    if parts > 1:
        rows.append({"type": "split", "photos": [], "sigmas": None})
    return rows
