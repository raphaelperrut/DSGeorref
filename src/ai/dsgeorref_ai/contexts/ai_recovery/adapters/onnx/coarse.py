"""Choosing LoFTR's coarse matches (EPIC-112 Lote 1, ADR-074): the dual softmax and the
mutual best cells, in numpy, without ever holding more than one full score matrix.

An 832 x 832 image has 10816 cells of 8 x 8 px, so the matrix has 117 million scores
(470 MB in float32); the softmax over the rows and the one over the columns are applied
block by block. Same rule as the authors' code: a match is the best of its row and of its
column, above THRESHOLD, and never within BORDER cells of an edge.
"""

from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray

THRESHOLD = 0.2
TEMPERATURE = 0.1
BORDER = 2  # cells
BLOCK = 1024  # rows at a time
GRAPH = Path(__file__).with_name("dual_softmax.onnx")  # tools/modelpacks/build_dual_softmax.py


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
    return _kept(best, value, column, allowed)


def mutual_best_on_card(
    card: Any,
    a: NDArray[np.float32],
    b: NDArray[np.float32],
    allowed: tuple[NDArray[np.bool_], NDArray[np.bool_]],
) -> Coarse:
    """The same, by the session of GRAPH on the video card (EPIC-101): on the processor it would
    take longer than all the rest of the match, which the card does."""
    scale = np.asarray(1.0 / (a.shape[1] * TEMPERATURE), np.float32)
    best, value, column = card.run(None, {"a": a, "b": b, "scale": scale})
    return _kept(best, value, column, allowed)


def _kept(
    best: NDArray[np.int64],
    value: NDArray[np.float32],
    column: NDArray[np.float32],
    allowed: tuple[NDArray[np.bool_], NDArray[np.bool_]],
) -> Coarse:
    keep = (value > THRESHOLD) & (value == column[best]) & allowed[0] & allowed[1][best]
    first = np.flatnonzero(keep)
    return Coarse(first, best[first], value[first])
