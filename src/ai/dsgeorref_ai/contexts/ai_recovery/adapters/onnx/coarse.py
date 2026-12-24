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
CARD_BLOCK = 2048  # rows at a time on the video card
CARD_CELLS = 10816  # the cells of the largest image: every block has the same size
FILLER = np.float32(-1e4)  # the score of a cell that only fills a block
# tools/modelpacks/build_dual_softmax.py
GRAPHS = tuple(Path(__file__).with_name(f"dual_softmax_{n}.onnx") for n in ("total", "share"))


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


def _filled(tokens: NDArray[np.float32], size: int) -> tuple[Any, NDArray[np.float32]]:
    """The tokens in a block of `size`, and what to add to the score of each of its places."""
    if len(tokens) == size:
        return np.ascontiguousarray(tokens), np.zeros(size, np.float32)
    block = np.zeros((size, tokens.shape[1]), np.float32)
    block[: len(tokens)] = tokens
    return block, np.where(np.arange(size) < len(tokens), np.float32(0), FILLER)


def mutual_best_on_card(
    card: Any,
    a: NDArray[np.float32],
    b: NDArray[np.float32],
    allowed: tuple[NDArray[np.bool_], NDArray[np.bool_]],
) -> Coarse:
    """The same, by the sessions of GRAPHS on the video card (EPIC-101): on the processor it
    would take longer than all the rest of the match, which the card does. In blocks of one
    size only: the whole matrix, or blocks that vary with the sheet, fill the card's memory,
    which then moves data instead of working."""
    scale = np.asarray(1.0 / (a.shape[1] * TEMPERATURE), np.float32)
    second, cols = _filled(b, max(len(b), CARD_CELLS))
    blocks = []
    for start in range(0, len(a), CARD_BLOCK):
        first, rows = _filled(a[start : start + CARD_BLOCK], CARD_BLOCK)
        blocks.append({"a": first, "b": second, "scale": scale, "rows": rows[:, None],
                       "cols": cols[None]})  # fmt: skip
    total = np.logaddexp.reduce([card[0].run(None, feeds)[0] for feeds in blocks], axis=0)
    found = [card[1].run(None, {**feeds, "total": np.float32(total)}) for feeds in blocks]
    best, value = (np.concatenate([f[k] for f in found])[: len(a)] for k in (0, 1))
    column = np.max([f[2] for f in found], axis=0)[: len(b)]
    return _kept(np.minimum(best, len(b) - 1), value, column, allowed)


def _kept(
    best: NDArray[np.int64],
    value: NDArray[np.float32],
    column: NDArray[np.float32],
    allowed: tuple[NDArray[np.bool_], NDArray[np.bool_]],
) -> Coarse:
    keep = (value > THRESHOLD) & (value == column[best]) & allowed[0] & allowed[1][best]
    first = np.flatnonzero(keep)
    return Coarse(first, best[first], value[first])
