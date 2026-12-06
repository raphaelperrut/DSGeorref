"""RootSIFT features detected tile by tile (EPIC-023 Lote 2, ADR-044).

SIFT over a whole aerial photo exhausts memory (spike #1127, 4 GB), so detection runs on
tiles that overlap by `overlap` pixels; a keypoint is kept only by the tile whose core
holds it, so the overlap never duplicates. Each tile keeps at most `cap` keypoints, the
strongest first (stable order, so equal responses keep their detection order).
RootSIFT is SIFT normalised to unit L1 norm and square-rooted, in float32: Euclidean
distance on it is the Hellinger kernel on SIFT (Arandjelović and Zisserman, 2012).
"""

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

Gray = NDArray[np.uint8]


@dataclass(frozen=True)
class Features:
    xy: NDArray[np.float64]  # (n, 2) working pixels, OpenCV centre convention
    descriptors: NDArray[np.float32]  # (n, 128) RootSIFT

    def __len__(self) -> int:
        return int(self.xy.shape[0])


def rootsift(descriptors: NDArray[np.float32]) -> NDArray[np.float32]:
    l1 = np.abs(descriptors).sum(axis=1, keepdims=True)
    return np.sqrt(descriptors / np.maximum(l1, 1e-7)).astype(np.float32)


def _tile(
    sift: cv2.SIFT, gray: Gray, mask: Gray, origin: tuple[int, int], size: int, overlap: int
) -> tuple[list[tuple[float, float]], list[NDArray[np.float32]], list[float]]:
    x, y = origin
    x0, y0 = max(0, x - overlap), max(0, y - overlap)
    sub_mask = mask[y0 : y + size + overlap, x0 : x + size + overlap]
    if not sub_mask.any():
        return [], [], []
    keypoints, desc = sift.detectAndCompute(
        gray[y0 : y + size + overlap, x0 : x + size + overlap], sub_mask
    )
    if not keypoints:  # OpenCV then returns no descriptor array at all
        return [], [], []
    points, kept, responses = [], [], []
    for kp, d in zip(keypoints, desc, strict=True):
        px, py = kp.pt[0] + x0, kp.pt[1] + y0
        if x <= px < x + size and y <= py < y + size:
            points.append((px, py))
            kept.append(d)
            responses.append(kp.response)
    return points, kept, responses


def detect(gray: Gray, mask: Gray, size: int, overlap: int, cap: int) -> Features:
    sift = cv2.SIFT.create()
    xy: list[tuple[float, float]] = []
    desc: list[NDArray[np.float32]] = []
    for y in range(0, gray.shape[0], size):
        for x in range(0, gray.shape[1], size):
            points, kept, responses = _tile(sift, gray, mask, (x, y), size, overlap)
            order = np.argsort(-np.asarray(responses), kind="stable")[:cap]
            xy += [points[i] for i in order]
            desc += [kept[i] for i in order]
    if not xy:
        return Features(np.zeros((0, 2)), np.zeros((0, 128), np.float32))
    return Features(np.asarray(xy, np.float64), rootsift(np.asarray(desc, np.float32)))
