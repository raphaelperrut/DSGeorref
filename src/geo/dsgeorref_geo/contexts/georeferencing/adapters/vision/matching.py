"""Putative correspondences between target and reference features (EPIC-023 Lote 2, ADR-044).

In order, each step explicit in the profile:
1. nearest two neighbours in the reference, by FLANN KD-tree (seeded: the forest is
   random) or brute force, the calibration oracle;
2. ratio test: the nearest must be clearly closer than the second;
3. reciprocal: the target feature must also be the nearest from the reference side;
4. unique: one reference feature serves at most one target feature, the closest;
5. spatial quota: on a grid over the target, each cell keeps its best matches only.
The result is sorted by target feature, so the same inputs always give the same list.
"""

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain.homography.profile import Matching
from .features import Features

Index = NDArray[np.intp]


@dataclass(frozen=True)
class Matches:
    target: Index  # indices into the target features
    reference: Index  # indices into the reference features
    distance: NDArray[np.float32]

    def __len__(self) -> int:
        return int(self.target.shape[0])


EMPTY = Matches(np.zeros(0, np.intp), np.zeros(0, np.intp), np.zeros(0, np.float32))


def _matcher(profile: Matching, seed: int) -> cv2.DescriptorMatcher:
    if profile.index == "brute_force":
        return cv2.BFMatcher(cv2.NORM_L2)
    cv2.setRNGSeed(seed)  # FLANN draws its randomised KD-trees from OpenCV's RNG
    return cv2.FlannBasedMatcher(
        {"algorithm": 1, "trees": profile.trees}, {"checks": profile.checks}
    )


def _ratio(a: Features, b: Features, profile: Matching, seed: int) -> Matches:
    pairs = _matcher(profile, seed).knnMatch(a.descriptors, b.descriptors, k=2)
    kept = [
        (m[0].queryIdx, m[0].trainIdx, m[0].distance)
        for m in pairs
        if len(m) == 2 and m[0].distance < profile.ratio * m[1].distance
    ]
    if not kept:
        return EMPTY
    q, t, d = zip(*kept, strict=True)
    return Matches(np.asarray(q, np.intp), np.asarray(t, np.intp), np.asarray(d, np.float32))


def _reciprocal(found: Matches, a: Features, b: Features, profile: Matching, seed: int) -> Matches:
    back = _matcher(profile, seed).match(b.descriptors[found.reference], a.descriptors)
    keep = np.asarray([m.trainIdx for m in back], np.intp) == found.target
    return _select(found, np.flatnonzero(keep))


def _select(found: Matches, rows: Index) -> Matches:
    rows = np.sort(rows)
    return Matches(found.target[rows], found.reference[rows], found.distance[rows])


def _unique(found: Matches) -> Matches:
    order = np.lexsort((found.target, found.distance))  # closest first, ties by target
    _, first = np.unique(found.reference[order], return_index=True)
    return _select(found, order[first])


def _quota(
    found: Matches, a: Features, shape: tuple[int, int], grid: int, per_cell: int
) -> Matches:
    rows, cols = shape
    xy = a.xy[found.target]
    cell_x = np.clip((xy[:, 0] * grid / cols).astype(np.intp), 0, grid - 1)
    cell_y = np.clip((xy[:, 1] * grid / rows).astype(np.intp), 0, grid - 1)
    cell = cell_y * grid + cell_x
    order = np.lexsort((found.target, found.distance, cell))
    rank = np.arange(order.size) - np.searchsorted(cell[order], cell[order], side="left")
    return _select(found, order[rank < per_cell])


def match(
    a: Features, b: Features, target_shape: tuple[int, int], profile: Matching, seed: int
) -> Matches:
    """Correspondences from target features `a` to reference features `b`."""
    if len(a) < 2 or len(b) < 2:
        return EMPTY
    found = _ratio(a, b, profile, seed)
    if len(found) and profile.reciprocal:
        found = _reciprocal(found, a, b, profile, seed)
    if len(found) and profile.unique:
        found = _unique(found)
    if len(found) and profile.spatial_quota is not None:
        found = _quota(found, a, target_shape, *profile.spatial_quota)
    return found
