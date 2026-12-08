"""Guided matching for a finer pyramid level (EPIC-047 Lote 2, ADR-044, REQ-MAT-001).

At a finer level the previous homography already says where each target feature should
land in the reference: `predicted`, in this level's reference pixels. A target feature is
then compared only with the reference features within `radius` pixels of that point,
never with the whole image. Among them:
1. ratio: with two or more candidates, the nearest descriptor must be clearly closer than
   the second (the profile's ratio); a lone candidate is kept, the place itself being the
   evidence and the estimator the judge;
2. unique: one reference feature serves at most one target feature, the closest.
The search uses a grid of `radius`-sized cells, so each feature looks at nine cells only.
The result is sorted by target feature: the same inputs always give the same list.
"""

import numpy as np
from numpy.typing import NDArray

from .features import Features
from .matching import EMPTY, Matches, _unique

Points = NDArray[np.float64]


def _cells(
    xy: Points, size: float
) -> tuple[NDArray[np.int64], NDArray[np.intp], NDArray[np.int64]]:
    """The reference features sorted by grid cell, and each cell's key."""
    cell = np.floor(xy / size).astype(np.int64)
    keys = cell[:, 0] * 1_000_003 + cell[:, 1]
    order = np.argsort(keys, kind="stable")
    return keys[order], order, cell


def _near(
    keys: NDArray[np.int64], order: NDArray[np.intp], point: NDArray[np.float64], size: float
) -> NDArray[np.intp]:
    cx, cy = np.floor(point / size).astype(np.int64)
    found = []
    for dx in (-1, 0, 1):
        key = (cx + dx) * 1_000_003 + np.arange(cy - 1, cy + 2)
        lo, hi = np.searchsorted(keys, key, "left"), np.searchsorted(keys, key, "right")
        found += [order[a:b] for a, b in zip(lo, hi, strict=True) if b > a]
    return np.concatenate(found) if found else np.zeros(0, np.intp)


def guided_match(
    a: Features, b: Features, predicted: Points, radius: float, ratio: float
) -> Matches:
    """Target features `a` (with their predicted reference positions) against `b`."""
    if not len(a) or not len(b):
        return EMPTY
    keys, order, _ = _cells(b.xy, radius)
    rows: list[tuple[int, int, float]] = []
    for i in range(len(a)):
        near = _near(keys, order, predicted[i], radius)
        if near.size == 0:
            continue
        near = near[np.sum(np.square(b.xy[near] - predicted[i]), axis=1) <= radius * radius]
        if near.size == 0:
            continue
        distance = np.linalg.norm(b.descriptors[near] - a.descriptors[i], axis=1)
        best = np.argsort(distance, kind="stable")[:2]
        if best.size == 2 and not distance[best[0]] < ratio * distance[best[1]]:
            continue
        rows.append((i, int(near[best[0]]), float(distance[best[0]])))
    if not rows:
        return EMPTY
    q, t, d = zip(*rows, strict=True)
    found = Matches(np.asarray(q, np.intp), np.asarray(t, np.intp), np.asarray(d, np.float32))
    return _unique(found)
