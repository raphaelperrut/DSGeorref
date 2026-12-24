"""What the first real lot taught about where a mosaic puts its photos (EPIC-101, ADR-075 D13).

A large relative mosaic bends: the error of each overlap adds to the next, and at the ends of a
real one of 62 photos a photo fell 3.4 km from where the groups put it, though the sheet was the
right one. The groups are small, bend little, and agreed within 250 m. So the whole mosaic says
which sheet, the groups that agree say where, and the photos no group confirmed follow the same
bend (`straightened`).

A part of the lot that touches nothing is beside the others all the same: it was flown over the
same area. When its best sheet puts it right beside what is already placed, that is enough to
look there (`beside`). A wrong guess costs time, never a wrong photo: the SGV judges each one.
"""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from math import cos, radians

import numpy as np
from numpy.typing import NDArray

from .locating import M_LAT, M_LON, Hypothesis, Position, apart_m, disagreement

BENT = 12  # photos in common for a bend (quadratic); below it, only a turn and a stretch
STRAIGHT = 4  # below it, the whole mosaic is only moved


def _terms(ground: NDArray[np.float64], photos: int) -> NDArray[np.float64]:
    x, y = ground[:, 0], ground[:, 1]
    columns = [np.ones(len(ground))]
    if photos >= STRAIGHT:
        columns += [x, y]
    if photos >= BENT:
        columns += [x * x, x * y, y * y]
    return np.stack(columns, axis=1)


def straightened(whole: Hypothesis, parts: Sequence[Hypothesis]) -> Hypothesis:
    """The whole mosaic with each photo where the parts that agree put it (the mean), and the
    others moved by the smooth correction that takes the whole to the parts."""
    seen: dict[str, list[Position]] = {}
    for part in parts:
        for photo, position in part.positions.items():
            seen.setdefault(photo, []).append(position)
    told = {p: (float(np.mean([x for x, _ in at])), float(np.mean([y for _, y in at])))
            for p, at in seen.items()}  # fmt: skip
    both = sorted(set(told) & set(whole.positions))
    rest = sorted(set(whole.positions) - set(told))
    if not both or not rest:
        return replace(whole, positions={**whole.positions, **told})
    here = np.array([whole.positions[p] for p in both], np.float64)
    there = np.array([told[p] for p in both], np.float64)
    centre = here.mean(axis=0)
    # in tens of kilometres around the middle, so that the terms have like sizes
    unit = np.array([M_LON * cos(radians(centre[1])), M_LAT]) / 10_000.0
    terms = _terms((here - centre) * unit, len(both))
    move = np.linalg.lstsq(terms, (there - here) * unit, rcond=None)[0]
    left = np.array([whole.positions[p] for p in rest], np.float64)
    moved = left + _terms((left - centre) * unit, len(both)) @ move / unit
    found = {p: (float(x), float(y)) for p, (x, y) in zip(rest, moved, strict=True)}
    return replace(whole, positions=found | told)


def held_by_parts(
    every: Sequence[Hypothesis], whole: str | None, agreed: Sequence[Hypothesis], reach_m: float
) -> list[Hypothesis]:
    """The agreed set, with the whole mosaic straightened by its parts. Two parts or more that
    agree also bring in a whole mosaic they do not agree with, when it bent less than
    `reach_m`: it is on the same place."""
    parts = [h for h in agreed if h.group != whole]
    own = [h for h in agreed if h.group == whole]
    if len(parts) >= 2 and not own:
        gaps = ((disagreement(h, p), h) for h in every if h.group == whole for p in parts)
        near = [h for gap, h in gaps if gap is not None and gap <= reach_m]
        own = near[:1]
    if not parts or not own:
        return list(agreed)
    return [straightened(own[0], parts), *parts]


def beside(found: Hypothesis, placed: Iterable[Position], reach_m: float) -> bool:
    """Whether some photo of the group falls within `reach_m` of one already placed."""
    others = list(placed)
    return any(apart_m(p, q) <= reach_m for p in found.positions.values() for q in others)
