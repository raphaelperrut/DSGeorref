"""Choosing LoFTR's coarse matches (EPIC-112 Lote 1, ADR-074): the dual softmax and the
mutual best cells, in numpy, without ever holding more than one full score matrix.

An 832 x 832 image has 10816 cells of 8 x 8 px, so the matrix has 117 million scores
(470 MB in float32); the softmax over the rows and the one over the columns are applied
block by block. Same rule as the authors' code: a match is the best of its row and of its
column, above THRESHOLD, and never within BORDER cells of an edge.
"""

from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

THRESHOLD = 0.2
TEMPERATURE = 0.1
BORDER = 2  # cells
BLOCK = 1024  # rows at a time


class Coarse(NamedTuple):
    first: NDArray[np.int64]  # cells of the first image, increasing
    second: NDArray[np.int64]  # their cells in the second
    score: NDArray[np.float32]


def inside(shape: tuple[int, int]) -> NDArray[np.bool_]:
    """The cells of a (rows, cols) grid away from its edges, flat."""
    keep = np.zeros(shape, bool)
    keep[BORDER : shape[0] - BORDER, BORDER : shape[1] - BORDER] = True
    return keep.ravel()


def mutual_best(
    a: NDArray[np.float32],
    b: NDArray[np.float32],
    allowed: tuple[NDArray[np.bool_], NDArray[np.bool_]],
) -> Coarse:
    """The matches between tokens a (n, c) and b (m, c); `allowed` says which cells count."""
    scores = (a @ b.T) / (a.shape[1] * TEMPERATURE)
    top = scores.max(axis=0)
    total = np.zeros(len(b), np.float64)
    for start in range(0, len(a), BLOCK):
        total += np.exp(scores[start : start + BLOCK] - top).sum(axis=0, dtype=np.float64)
    best = np.zeros(len(a), np.int64)
    value = np.zeros(len(a), np.float32)
    column = np.zeros(len(b), np.float32)
    for start in range(0, len(a), BLOCK):
        block = scores[start : start + BLOCK]
        rows = np.exp(block - block.max(axis=1, keepdims=True))
        rows /= rows.sum(axis=1, keepdims=True)
        rows *= np.exp(block - top) / total.astype(np.float32)
        best[start : start + BLOCK] = rows.argmax(axis=1)
        value[start : start + BLOCK] = rows.max(axis=1)
        column = np.maximum(column, rows.max(axis=0))
    keep = (value > THRESHOLD) & (value == column[best]) & allowed[0] & allowed[1][best]
    first = np.flatnonzero(keep)
    return Coarse(first, best[first], value[first])
