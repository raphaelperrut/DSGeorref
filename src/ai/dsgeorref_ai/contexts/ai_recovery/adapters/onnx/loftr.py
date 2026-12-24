"""LoFTR outdoor on ONNX Runtime (EPIC-112 Lote 1, ADR-074, REQ-AI-018).

The semi-dense step between DISK + LightGlue (sparse) and any future dense matcher: it
looks for no keypoints, it compares the two images cell by cell (8 x 8 px), so it still
matches where the land changed and few corners survive. The pack has three models, turned
from the authors' weights by tools/modelpacks/export_loftr_onnx.py.

For each pair of working images:
1. what is outside a mask is zeroed; sizes are padded with zeros to a multiple of 8;
2. the target must fit in MAX_SIDE_PX (the size LoFTR was made for); a larger one is this
   pair's problem, with the way out in the message (a larger working GSD);
3. a larger reference window is cut in overlapping tiles and the target is matched with
   each one; a target cell keeps only its best score over the tiles;
4. the matches off either mask are dropped and the `max_keypoints` best scores kept.

For the national triage, the same images are compared again and again: `describe` gives the
coarse map of one image, in half precision, and `match_described` compares two of them. With
no fine map, a match is good to one cell (8 px), which is enough to rank sheets.

LoFTR puts the centre of pixel 0 at 0.5; the runner gives the centre convention of the
matching (pixel 0 at 0.0). A failure of the runtime on one pair is that pair's problem
(`ExternalMatcherFailed`), never a crash of the whole batch.
"""

from collections.abc import Mapping
from typing import Any

import numpy as np
from dsgeorref_geo.contexts.georeferencing.domain.homography import ExternalMatcherFailed
from numpy.typing import NDArray

from ...domain import RunnerSettings
from .coarse import GRAPHS, Coarse, inside, mutual_best, mutual_best_on_card
from .runtime import device, sessions

FEATURES, COARSE, FINE = "loftr_features.onnx", "loftr_coarse.onnx", "loftr_fine.onnx"
MAX_SIDE_PX = 832
STEP_PX = 480  # between tiles of a large reference: they share 352 px or more
CELL = 8  # px of a coarse cell
FINE_PX = 2  # px of a cell of the fine map
WINDOW = 5  # fine cells
FINE_BATCH = 1024
Points = NDArray[np.float64]
Gray = NDArray[np.uint8]


def _padded(gray: Gray, mask: Gray) -> tuple[NDArray[np.float32], NDArray[np.bool_]]:
    """The image in [0, 1], zero outside the mask, and which coarse cells sit on the mask."""
    rows, cols = (-(-n // CELL) * CELL for n in gray.shape)
    image = np.zeros((rows, cols), np.float32)
    image[: gray.shape[0], : gray.shape[1]] = np.where(mask > 0, gray, 0) / np.float32(255)
    valid = np.zeros((rows, cols), bool)
    valid[: gray.shape[0], : gray.shape[1]] = mask > 0
    return image, valid[::CELL, ::CELL]


def tile_starts(size: int) -> list[int]:
    """Where the tiles of one side of the reference start, the last one flush with its end."""
    if size <= MAX_SIDE_PX:
        return [0]
    last = -(-(size - MAX_SIDE_PX) // CELL) * CELL
    return [*range(0, last, STEP_PX), last]


def _windows(fine: NDArray[np.float32], cells: NDArray[np.int64], cols: int) -> Any:
    """The WINDOW x WINDOW fine cells around each coarse cell, (matches, 25, channels)."""
    half, stride = WINDOW // 2, CELL // FINE_PX
    around = np.pad(fine[0], ((0, 0), (half, half), (half, half)))
    steps = np.arange(WINDOW)
    r = (cells // cols * stride)[:, None, None] + steps[None, :, None]
    c = (cells % cols * stride)[:, None, None] + steps[None, None, :]
    return np.ascontiguousarray(around[:, r, c].transpose(1, 2, 3, 0).reshape(len(cells), -1, 128))


class Loftr:
    """Implements the external matcher of georeferencing (vision/correspondences.py)."""

    def __init__(self, models: dict[str, bytes], settings: RunnerSettings, minimum: str):
        self.settings = settings
        names = (FEATURES, COARSE, FINE)
        self.version, built = sessions(models, names, settings.threads, minimum)
        self._features, self._coarse, self._fine = built
        self._card = None
        if device() == "cuda":
            graphs = {g.name: g.read_bytes() for g in GRAPHS}
            self._card = sessions(graphs, tuple(graphs), settings.threads, minimum, True)[1]

    def match(
        self, target: Gray, target_mask: Gray, reference: Gray, reference_mask: Gray
    ) -> tuple[Points, Points, int, int]:
        if max(target.shape) > MAX_SIDE_PX:
            raise ExternalMatcherFailed(
                f"a foto tem {max(target.shape)} px na resolução de trabalho e o LoFTR aceita até "
                f"{MAX_SIDE_PX}: use um GSD de trabalho maior no perfil"
            )
        try:
            return self._match(target, target_mask, reference, reference_mask)
        except Exception as error:  # out of memory or the runtime's own failure, one pair
            raise ExternalMatcherFailed(f"o casador de IA falhou neste par: {error}") from error

    def _chosen(self, tokens: Any, allowed: tuple[NDArray[np.bool_], NDArray[np.bool_]]) -> Coarse:
        if self._card is None:
            return mutual_best(tokens[0][0], tokens[1][0], allowed)
        return mutual_best_on_card(self._card, tokens[0][0], tokens[1][0], allowed)

    def _maps(self, gray: Gray, mask: Gray) -> tuple[Any, Any, NDArray[np.bool_]]:
        image, cells = _padded(gray, mask)
        coarse, fine = self._features.run(None, {"image": image[None, None]})
        return coarse, fine, cells

    def describe(self, image: Gray, mask: Gray) -> dict[str, NDArray[Any]]:
        if max(image.shape) > MAX_SIDE_PX:
            raise ExternalMatcherFailed(f"o LoFTR aceita imagens de até {MAX_SIDE_PX} px")
        try:
            coarse, _, cells = self._maps(image, mask)
        except Exception as error:  # out of memory or the runtime's own failure
            raise ExternalMatcherFailed(f"o casador de IA falhou na imagem: {error}") from error
        return {"coarse": np.asarray(coarse, np.float16), "cells": cells}

    def match_described(
        self, target: Mapping[str, NDArray[Any]], reference: Mapping[str, NDArray[Any]]
    ) -> tuple[Points, Points]:
        cells = target["cells"], reference["cells"]
        feeds = {f"coarse{k}": np.asarray(m["coarse"], np.float32)
                 for k, m in enumerate((target, reference))}  # fmt: skip
        try:
            tokens = self._coarse.run(None, feeds)
        except Exception as error:
            raise ExternalMatcherFailed(f"o casador de IA falhou neste par: {error}") from error
        allowed = tuple(inside((c.shape[0], c.shape[1])) & c.ravel() for c in cells)
        chosen = self._chosen(tokens, (allowed[0], allowed[1]))
        best = np.sort(np.argsort(-chosen.score, kind="stable")[: self.settings.max_keypoints])
        a, b = (
            np.stack([n[best] % c.shape[1], n[best] // c.shape[1]], 1) * float(CELL) - 0.5
            for n, c in zip((chosen.first, chosen.second), cells, strict=True)
        )
        return a, b

    def _match(
        self, target: Gray, target_mask: Gray, reference: Gray, reference_mask: Gray
    ) -> tuple[Points, Points, int, int]:
        one = self._maps(target, target_mask)
        found = []
        for top in tile_starts(reference.shape[0]):
            for left in tile_starts(reference.shape[1]):
                part = np.s_[top : top + MAX_SIDE_PX, left : left + MAX_SIDE_PX]
                if not one[2].any() or not (reference_mask[part] > 0).any():
                    continue
                a, b, score = self._pair(one, self._maps(reference[part], reference_mask[part]))
                found.append((a, b + np.array([left, top]), score))
        seen = int(np.count_nonzero(one[2]))
        cells = int(np.count_nonzero(reference_mask[::CELL, ::CELL]))
        if not found:
            empty = np.zeros((0, 2), np.float64)
            return empty, empty, seen, cells
        a, b, score = (np.concatenate(part) for part in zip(*found, strict=True))
        best = self._best(a, score, target.shape[1])
        return a[best] - 0.5, b[best] - 0.5, seen, cells

    def _best(self, points: Points, score: NDArray[np.float32], cols: int) -> NDArray[np.int64]:
        """One match per target cell, the best over the tiles; then the budget, by score."""
        order = np.argsort(-score, kind="stable")
        cell = points[order, 1] * (cols + CELL) + points[order, 0]
        _, first = np.unique(cell, return_index=True)
        kept = np.sort(first)[: self.settings.max_keypoints]
        return np.sort(order[kept])

    def _pair(self, one: Any, two: Any) -> tuple[Points, Points, NDArray[np.float32]]:
        tokens = self._coarse.run(None, {"coarse0": one[0], "coarse1": two[0]})
        allowed = tuple(inside(m[2].shape) & m[2].ravel() for m in (one, two))
        chosen = self._chosen(tokens, (allowed[0], allowed[1]))
        cols = one[2].shape[1], two[2].shape[1]
        offset = self._offsets(one[1], two[1], tokens, chosen, cols)
        a = np.stack([chosen.first % cols[0], chosen.first // cols[0]], 1) * float(CELL)
        b = np.stack([chosen.second % cols[1], chosen.second // cols[1]], 1) * float(CELL)
        return a, b + offset * (WINDOW // 2 * FINE_PX), chosen.score

    def _offsets(
        self, fine0: Any, fine1: Any, tokens: Any, chosen: Coarse, cols: tuple[int, int]
    ) -> Points:
        found = [np.zeros((0, 2), np.float64)]
        for start in range(0, len(chosen.first), FINE_BATCH):
            i = chosen.first[start : start + FINE_BATCH]
            j = chosen.second[start : start + FINE_BATCH]
            feeds = {
                "windows0": _windows(fine0, i, cols[0]),
                "windows1": _windows(fine1, j, cols[1]),
                "tokens0": tokens[0][0][i],
                "tokens1": tokens[1][0][j],
            }
            found.append(self._fine.run(None, feeds)[0].astype(np.float64))
        return np.concatenate(found)
