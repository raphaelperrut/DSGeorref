"""Where a lot falls, by the groups of its relative mosaic (EPIC-101, ADR-075, asked by the
Owner on 23/12/2026).

The largest mosaic leads: it is searched in the whole of Brazil, because what decides that
search is the ground it covers. The groups it was cut into then confirm it, each around the
sheet the lead found and in the turn it predicts. Two of them **agree** when both put the
photos they share in the same place, within `tolerance_m`. The answer is the largest set held
together by agreement, with one sheet each: the whole mosaic and at least one group, or more
than half of the groups. A whole mosaic no group confirms still counts when its sheet stands
out (placing.clear). When there is no answer, a group leads, up to `max_leads` searches of
Brazil. A group that disagrees stays out of the area, with its reason.

The parts of a lot that do not touch are searched one after the other: once one is settled,
the others are only searched around it. A part of a single group has nobody to agree with: it
needs a sheet that stands out, or that puts it right beside the rest of the lot
(straightening.py), or the operator.

The search says where to look, never where a photo is: the SGV judges each photo.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

Position = tuple[float, float]
M_LAT, M_LON = 110_574.0, 111_320.0


@dataclass(frozen=True)
class Hypothesis:
    """A group on one of the sheets its search found."""

    group: str
    mi: str
    inliers: int
    positions: Mapping[str, Position]  # every photo of the group, borrowed ones too
    footprint: tuple[Position, ...] = ()  # the corners of the group's mosaic
    turn_deg: float = 0.0  # of the mosaic, to lie on the ground
    turns: Mapping[str, float] = field(default_factory=dict)  # of each photo, to lie north up


@dataclass(frozen=True)
class Search:
    """What was searched: `near` is the group it was searched around, None for Brazil."""

    group: str
    near: str | None
    found: tuple[Hypothesis, ...]


def apart_m(a: Position, b: Position) -> float:
    lat = math.radians((a[1] + b[1]) / 2)
    return math.hypot((a[0] - b[0]) * M_LON * math.cos(lat), (a[1] - b[1]) * M_LAT)


def disagreement(a: Hypothesis, b: Hypothesis) -> float | None:
    """The largest distance between where the two put a photo they share; None without one."""
    both = set(a.positions) & set(b.positions)
    return max((apart_m(a.positions[p], b.positions[p]) for p in both), default=None)


def _grown(seed: Hypothesis, every: Sequence[Hypothesis], tolerance_m: float) -> list[Hypothesis]:
    """The set of agreeing groups the seed belongs to, one sheet per group, best fit first."""
    chosen = {seed.group: seed}
    while True:
        fits = []
        for other in every:
            if other.group in chosen:
                continue
            gaps = [g for h in chosen.values() if (g := disagreement(h, other)) is not None]
            if gaps and max(gaps) <= tolerance_m:
                fits.append((max(gaps), other.group, other.mi, other))
        if not fits:
            return list(chosen.values())
        best = min(fits, key=lambda f: f[:3])[3]
        chosen[best.group] = best


def agreed(
    every: Sequence[Hypothesis], groups: Sequence[str], whole: str | None, tolerance_m: float
) -> list[Hypothesis]:
    """The agreeing groups that settle the component, or nothing. `whole`: the mosaic the
    `groups` were cut from, when it was searched too."""
    sets = [_grown(h, every, tolerance_m) for h in every]
    best = max(sets, key=lambda s: (len(s), sum(h.inliers for h in s)), default=[])
    parts = [h for h in best if h.group != whole]
    enough = 2 * len(parts) > len(groups) or (len(parts) >= 1 and len(best) > len(parts))
    # two groups on the sheet the whole mosaic found: it bent, and they are right (ADR-075 D13)
    led = {h.mi for h in every if h.group == whole}
    enough = enough or (len(parts) >= 2 and any(h.mi in led for h in parts))
    return sorted(best, key=lambda h: h.group) if enough else []


def following(
    groups: Sequence[str],
    searches: Sequence[Search],
    settled: bool,
    max_leads: int,
    beside: str | None,
) -> tuple[str, str | None] | None:
    """The next search of a component, as (group, the lead it is searched around or None for
    Brazil); None when there is nothing left to do. `groups` in the order they lead;
    `beside` is the lead of a component already settled."""
    if beside is not None:
        rest = _unseen(groups, searches, beside)
        return (rest[0], beside) if rest else None
    leads = [s for s in searches if s.near is None]
    if leads and leads[-1].found:
        rest = _unseen(groups, searches, leads[-1].group)
        if rest:
            return rest[0], leads[-1].group
    if settled or len(leads) >= max_leads:
        return None
    led = {s.group for s in leads}
    return next(((g, None) for g in groups if g not in led), None)


def _unseen(groups: Sequence[str], searches: Sequence[Search], lead: str) -> list[str]:
    """The groups still to be searched around this lead. One that led before and got it wrong
    is asked again: around the right place it may see it."""
    seen = {s.group for s in searches if s.near == lead}
    return [g for g in groups if g != lead and g not in seen]


def half_turn(degrees: float) -> float:
    """The same turn from -180 to 180, to the tenth of a degree."""
    return round((degrees + 180.0) % 360.0 - 180.0, 1)


def turn_between(
    photo: tuple[float, float], here: Sequence[Sequence[float]], there: Sequence[Sequence[float]]
) -> float:
    """How much (degrees, clockwise on screen) the mosaic `here` must turn to lie as the mosaic
    `there`, by a photo both hold: its size, and its homography to each."""

    def direction(matrix: Sequence[Sequence[float]]) -> float:
        def at(x: float, y: float) -> tuple[float, float]:
            u, v, w = (row[0] * x + row[1] * y + row[2] for row in matrix)
            return u / w, v / w

        (x0, y0), (x1, y1) = at(photo[0] / 4, photo[1] / 2), at(3 * photo[0] / 4, photo[1] / 2)
        return math.degrees(math.atan2(y1 - y0, x1 - x0))

    turn = direction(there) - direction(here)
    return (turn + 180.0) % 360.0 - 180.0


def placed(chosen: Sequence[Hypothesis]) -> dict[str, Position]:
    """Each photo where the groups that agree put it (the mean, when they share it)."""
    seen: dict[str, list[Position]] = {}
    for hypothesis in chosen:
        for photo, position in hypothesis.positions.items():
            seen.setdefault(photo, []).append(position)
    return {
        p: (sum(x for x, _ in at) / len(at), sum(y for _, y in at) / len(at))
        for p, at in sorted(seen.items())
    }


def turned(chosen: Sequence[Hypothesis]) -> dict[str, float]:
    """How much (degrees, clockwise) each photo must turn to lie north up, by the group with
    the most points among those that hold it. A strip flown the other way gives about 180."""
    found: dict[str, float] = {}
    for hypothesis in sorted(chosen, key=lambda h: h.inliers):
        found |= hypothesis.turns
    return found


def area(footprints: Sequence[Sequence[Position]], margin_km: float) -> dict[str, Any]:
    """The rectangle that holds every footprint, with the safety margin around it."""
    xs = [x for f in footprints for x, _ in f]
    ys = [y for f in footprints for _, y in f]
    lat = math.radians((min(ys) + max(ys)) / 2)
    dx, dy = margin_km * 1000 / (M_LON * math.cos(lat)), margin_km * 1000 / M_LAT
    bounds = [min(xs) - dx, min(ys) - dy, max(xs) + dx, max(ys) + dy]
    return {"bounds": [round(v, 5) for v in bounds], "margin_km": margin_km}
