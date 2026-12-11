"""DISK in tiles, so memory does not grow with the image (EPIC-050 Lote 4).

DISK returns a dense descriptor map (128 floats per pixel) before picking keypoints: a
whole AST-10 reference window at 8 m (thousands of pixels a side) needs gigabytes, and
ONNX Runtime fails with "bad allocation". So the image is read in tiles of TILE pixels
with OVERLAP pixels of context on each side; a keypoint belongs to the tile whose core
holds it, so none is found twice and none is lost at a seam.

The keypoint budget is split among the tiles by how much of the mask each core holds, and
each tile keeps its strongest keypoints up to its share: the keypoints are spread over
the whole image instead of crowding into its most textured corner (the quadrant idea of
the December experiments). An image smaller than a tile is a single tile: the same
keypoints as before tiling.

Order is deterministic: tiles row by row, keypoints by score (stable).
"""

import math
from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray

TILE = 768  # pixels of a tile, context included: ~300 MB of descriptors at most
OVERLAP = 64  # context on each side of the core
STRIDE = 16  # DISK's own stride: tiles are padded with zeros to a multiple of it

Extract = Callable[
    [NDArray[np.float32]], tuple[NDArray[np.int64], NDArray[np.float32], NDArray[np.float32]]
]


def _cores(size: int) -> list[tuple[int, int]]:
    core = TILE - 2 * OVERLAP
    if size <= TILE:
        return [(0, size)]
    return [(start, min(start + core, size)) for start in range(0, size, core)]


def _run(
    gray: NDArray[np.uint8], window: tuple[int, int, int, int], extract: Extract
) -> tuple[NDArray[np.int64], NDArray[np.float32], NDArray[np.float32]]:
    r0, r1, c0, c1 = window
    rows, cols = r1 - r0, c1 - c0
    padded = np.zeros((-(-rows // STRIDE) * STRIDE, -(-cols // STRIDE) * STRIDE), np.float32)
    padded[:rows, :cols] = gray[r0:r1, c0:c1].astype(np.float32) / 255.0
    image = np.ascontiguousarray(np.repeat(padded[None, None], 3, axis=1))
    keypoints, scores, descriptors = extract(image)
    xy = keypoints.reshape(-1, 2).astype(np.int64) + np.array([c0, r0])
    return xy, scores.reshape(-1), descriptors.reshape(len(xy), -1)


def _quotas(shares: list[int], budget: int) -> list[int]:
    """`budget` split by `shares` (largest remainder): the quotas add up to the budget."""
    total = sum(shares)
    exact = [budget * share / total for share in shares]
    quotas = [math.floor(value) for value in exact]
    left = budget - sum(quotas)
    for index in sorted(range(len(exact)), key=lambda i: (quotas[i] - exact[i], i))[:left]:
        quotas[index] += 1
    return quotas


def tiled_features(
    gray: NDArray[np.uint8], mask: NDArray[np.uint8], extract: Extract, budget: int
) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """Keypoints (x, y, working pixels) and descriptors of `gray`, only inside `mask`,
    at most `budget` of them, spread over the tiles by their share of the mask."""
    rows, cols = gray.shape
    cores = [(t, b, lf, rt) for t, b in _cores(rows) for lf, rt in _cores(cols)]
    shares = [int(np.count_nonzero(mask[t:b, lf:rt])) for t, b, lf, rt in cores]
    found_xy: list[NDArray[np.float32]] = [np.zeros((0, 2), np.float32)]
    found_desc: list[NDArray[np.float32]] = [np.zeros((0, 128), np.float32)]
    if sum(shares) == 0:
        return found_xy[0], found_desc[0]
    for (top, bottom, left, right), quota in zip(cores, _quotas(shares, budget), strict=True):
        if quota == 0:
            continue
        rows_read = (max(top - OVERLAP, 0), min(bottom + OVERLAP, rows))
        cols_read = (max(left - OVERLAP, 0), min(right + OVERLAP, cols))
        xy, score, desc = _run(gray, (*rows_read, *cols_read), extract)
        x, y = xy[:, 0], xy[:, 1]
        keep = (x >= left) & (x < right) & (y >= top) & (y < bottom)
        keep[keep] = mask[y[keep], x[keep]] > 0
        order = np.argsort(-score[keep], kind="stable")[:quota]
        found_xy.append(xy[keep][order].astype(np.float32))
        found_desc.append(desc[keep][order].astype(np.float32))
    return np.concatenate(found_xy), np.ascontiguousarray(np.concatenate(found_desc), np.float32)
