"""Where a photo falls by the names of places written on it (EPIC-099 Lote 4, ADR-076 D5).

The same name is in many places of Brazil, so one alone says nothing. Two or more that fall
within one photo of each other, as far apart and in the same directions as they are written, do:
and only when no other place in the country has as many. A river is wide of its one point in the
gazetteer, so the uncertainty is large.
"""

from collections.abc import Mapping, Sequence
from itertools import combinations
from math import cos, hypot, radians
from typing import Any

from .noting import Match, Point, agreed

METRES = 111_320.0  # to the degree of latitude
ENOUGH = 2
REACH = 0.75  # of the side: from the middle of a photo to its corner


def _flat(place: Point, near: Point) -> Point:
    """Degrees to metres east and north of a place nearby."""
    return ((place[0] - near[0]) * METRES * cos(radians(near[1])), (place[1] - near[1]) * METRES)


def _around(terms: Sequence[Mapping[str, Any]], middle: Point, reach: float) -> list[Any]:
    """Per name, its place nearest to `middle`, when it is within reach."""
    found = []
    for term in terms:
        near = [(hypot(*_flat(tuple(p[:2]), middle)), tuple(p[:2])) for p in term["places"]]
        if near and min(near)[0] <= reach:
            found.append((term, min(near)[1]))
    return found


def _candidates(terms: Sequence[Mapping[str, Any]], side: float) -> list[tuple[Point, list[Any]]]:
    out = []
    for one, other in combinations(terms, 2):
        for a in one["places"]:
            for b in other["places"]:
                if abs(a[1] - b[1]) * METRES > 1.5 * side:
                    continue
                if hypot(*_flat(tuple(b[:2]), tuple(a[:2]))) <= 1.5 * side:
                    middle = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                    out.append((middle, _around(terms, middle, REACH * side)))
    return [c for c in out if len(c[1]) >= ENOUGH]


def placed(
    terms: Sequence[Mapping[str, Any]], side: Point, limit_m: float
) -> tuple[Point, float, int] | None:
    """The centre (degrees), the turn and how many names agree, when one place stands out.
    `terms`: `at`, fractions of the photo from its centre, and `places`, longitude, latitude."""
    wide = max(side)
    found = sorted(_candidates(terms, wide), key=lambda c: -len(c[1]))
    if not found:
        return None
    middle, names = found[0]
    rivals = [c for c in found if hypot(*_flat(c[0], middle)) > 2 * wide]
    if rivals and len(rivals[0][1]) >= len(names):
        return None
    matches: list[Match] = [
        ((t["at"][0] * side[0], -t["at"][1] * side[1]), _flat(at, middle)) for t, at in names
    ]
    found_at = agreed(matches, limit_m)
    if found_at is None:
        return None
    (x, y), turn, count = found_at
    latitude = middle[1] + y / METRES
    return (middle[0] + x / (METRES * cos(radians(middle[1]))), latitude), turn, count
