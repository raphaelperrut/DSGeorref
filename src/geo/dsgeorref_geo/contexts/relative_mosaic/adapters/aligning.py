"""Pairwise evidence of the relative mosaic (EPIC-098, ADR-073, REQ-MOS-003).

`photos(paths, profile)` reads each photo once, in grey, at 1/work_scale (area average),
with the frame margin masked, and finds its SIFT features (CLAHE first). `pairs` matches every
pair of photos (Lowe's ratio, USAC_MAGSAC) and keeps the overlaps with enough inliers.
The global alignment is in adjusting.py.
"""

import hashlib
import itertools
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
from numpy.typing import NDArray

from ..domain.graph import Edge
from ..domain.profile import MosaicProfile
from ..domain.quality import plausible

PROGRESS = 500


@dataclass(frozen=True)
class Photo:
    name: str
    path: Path
    sha256: str
    size: tuple[int, int]  # full-resolution width, height
    work: tuple[int, int]  # work width, height
    points: NDArray[np.float32]
    descriptors: NDArray[np.float32]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_photo(path: Path, profile: MosaicProfile) -> Photo:
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"foto ilegível: {path.name}")
    height, width = image.shape
    scale = profile.work_scale
    small = cv2.resize(image, (width // scale, height // scale), interpolation=cv2.INTER_AREA)
    h, w = small.shape
    margin = int(profile.frame_margin_ratio * min(h, w))
    mask = np.zeros_like(small)
    mask[margin : h - margin, margin : w - margin] = 255
    sift = cv2.SIFT.create(nfeatures=profile.features)
    keypoints, descriptors = sift.detectAndCompute(cv2.createCLAHE(2.0, (8, 8)).apply(small), mask)
    points = np.asarray([k.pt for k in keypoints], np.float32).reshape(-1, 2)
    found = cast(Any, descriptors)
    vectors = np.zeros((0, 128), np.float32) if found is None else np.asarray(found, np.float32)
    return Photo(path.stem, path, _sha256(path), (width, height), (w, h), points, vectors)


def pair(first: Photo, second: Photo, profile: MosaicProfile) -> Edge | None:
    if len(first.descriptors) < 8 or len(second.descriptors) < 8:
        return None
    matches = cv2.BFMatcher(cv2.NORM_L2).knnMatch(first.descriptors, second.descriptors, k=2)
    good = [m[0] for m in matches if len(m) == 2 and m[0].distance < profile.ratio * m[1].distance]
    if len(good) < profile.min_pair_inliers:
        return None
    src = first.points[[g.queryIdx for g in good]]
    dst = second.points[[g.trainIdx for g in good]]
    matrix, inliers = cv2.findHomography(
        src, dst, cv2.USAC_MAGSAC, profile.ransac_px, maxIters=10_000, confidence=0.999
    )
    count = int(inliers.sum()) if inliers is not None else 0
    if matrix is None or count < profile.min_pair_inliers:
        return None
    found = np.asarray(matrix, np.float64)
    size = (float(first.work[0]), float(first.work[1]))
    if not plausible(found, size, profile.max_pair_scale_ratio):
        return None
    return Edge(first.name, second.name, count, found)


def pairs(photos: Sequence[Photo], profile: MosaicProfile) -> list[Edge]:
    """Every pair of photos; the progress goes to stderr."""
    wanted = list(itertools.combinations(photos, 2))
    found = []
    for k, (first, second) in enumerate(wanted, 1):
        edge = pair(first, second, profile)
        if edge is not None:
            found.append(edge)
        if k % PROGRESS == 0 or k == len(wanted):
            print(f"sobreposições: {k}/{len(wanted)} pares", file=sys.stderr, flush=True)
    return found
