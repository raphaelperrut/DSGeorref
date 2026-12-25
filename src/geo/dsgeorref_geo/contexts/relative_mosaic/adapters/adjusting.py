"""The global alignment of a component (EPIC-098, ADR-073, REQ-MOS-003) and the overlaps it
gives up (EPIC-101, ADR-075).

`align` starts from the maximum spanning tree of a component and then solves every photo's
homography to the root's frame against all its overlaps at once: first block by block (each
photo in turn is refitted to where its neighbours put a grid of its points, the root held
fixed), then by Levenberg-Marquardt on every overlap. An overlap only touches two photos, so
the normal equations are added up overlap by overlap and a large lot costs what its overlaps
cost.

`settle` aligns and judges; while the alignment fails, one overlap that contradicts the others
is given up and the rest is aligned again, up to the profile's share of the overlaps. A wrong
overlap bends its neighbours, so the residuals may accuse the wrong one: first the one whose
cycles close worst (domain/cycles.py, which needs no alignment), the thinnest of them; when
every cycle closes, the one with the largest residual. An overlap that alone holds two parts
together is never given up here: the component stays refused, with that overlap named.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

import cv2
import numpy as np

from ..domain.cycles import measure
from ..domain.graph import Edge, Matrix, bridges, spanning_tree
from ..domain.quality import grid, judge

ROUNDS = 50
STILL_PX = 1e-3
BUDGETS = 5000, 500  # local and long cycles measured to find a wrong overlap
Sizes = Mapping[str, tuple[float, float]]


def _targets(
    name: str, edges: Sequence[Edge], to_frame: Mapping[str, Matrix], size: tuple[float, float]
) -> tuple[Matrix, Matrix]:
    """Grid points of `name` and where its neighbours put them in the frame."""
    points = grid(size)
    sources, targets = [], []
    for edge in edges:
        other = edge.b if edge.a == name else edge.a
        step = edge.homography if edge.a == name else np.linalg.inv(edge.homography)
        moved = to_frame[other] @ step @ points
        weight = int(np.ceil(np.sqrt(edge.inliers) / 4))
        sources += [points[:2].T] * weight
        targets += [(moved[:2] / moved[2]).T] * weight
    return np.vstack(sources), np.vstack(targets)


def align(
    part: Sequence[str], edges: Sequence[Edge], sizes: Sizes
) -> tuple[str, dict[str, Matrix]]:
    """The root and every photo's work pixels -> the root's work pixels."""
    inside = [e for e in edges if e.a in part and e.b in part]
    touching = {n: [e for e in inside if n in (e.a, e.b)] for n in part}
    root, to_frame = spanning_tree(part, inside)
    for _ in range(ROUNDS):
        moved = 0.0
        for name in sorted(part):
            if name == root:
                continue
            src, dst = _targets(name, touching[name], to_frame, sizes[name])
            fitted = cast(Any, cv2.findHomography(src, dst, 0)[0])
            if fitted is None:  # degenerate targets: keep the tree's answer
                continue
            matrix = np.asarray(fitted, np.float64)
            corners = grid(sizes[name])
            before = to_frame[name] @ corners
            after = matrix @ corners
            moved = max(
                moved, float(np.max(np.hypot(*(before[:2] / before[2] - after[:2] / after[2]))))
            )
            to_frame[name] = matrix / matrix[2, 2]
        if moved < STILL_PX:
            break
    return root, _refine(root, sorted(part), inside, sizes, to_frame)


def _projected(params: Matrix, points: Matrix) -> tuple[Matrix, Matrix]:
    """Where the homography of eight parameters puts the points, and the derivative of that
    by each parameter (points x 2, points x 2 x 8)."""
    x, y, w = points
    matrix = np.append(params, 1.0).reshape(3, 3)
    u, v, d = matrix @ points
    zero = np.zeros_like(x)
    first = np.stack([x, y, w, zero, zero, zero, -u / d * x, -u / d * y], axis=1)
    second = np.stack([zero, zero, zero, x, y, w, -v / d * x, -v / d * y], axis=1)
    return np.stack([u / d, v / d], axis=1), np.stack([first, second], axis=1) / d[:, None, None]


def _cost(params: Matrix, terms: Sequence[tuple[int, int, float, Matrix, Matrix]]) -> float:
    total = 0.0
    for a, b, weight, here, there in terms:
        diff = _projected(params[a], here)[0] - _projected(params[b], there)[0]
        total += float(np.sum((diff * weight) ** 2))
    return total


def _normal(
    params: Matrix, terms: Sequence[tuple[int, int, float, Matrix, Matrix]]
) -> tuple[Matrix, Matrix]:
    """The normal equations of every overlap (the two photos of each)."""
    count = 8 * len(params)
    normal, gradient = np.zeros((count, count)), np.zeros(count)
    for a, b, weight, here, there in terms:
        pa, ja = _projected(params[a], here)
        pb, jb = _projected(params[b], there)
        diff = ((pa - pb) * weight).reshape(-1)
        both = np.hstack([ja.reshape(-1, 8), -jb.reshape(-1, 8)]) * weight
        where = np.r_[8 * a : 8 * a + 8, 8 * b : 8 * b + 8]
        normal[np.ix_(where, where)] += both.T @ both
        gradient[where] += both.T @ diff
    return normal, gradient


def _refine(
    root: str,
    names: Sequence[str],
    edges: Sequence[Edge],
    sizes: Sizes,
    to_frame: dict[str, Matrix],
) -> dict[str, Matrix]:
    """Levenberg-Marquardt on every overlap at once, from the block solution: the least
    squares of all the pairwise evidence, the root held fixed."""
    if len(names) < 2 or not edges:
        return to_frame
    index = {n: k for k, n in enumerate(names)}
    terms = [
        (index[e.a], index[e.b], float(np.sqrt(e.inliers)) / 10, grid(sizes[e.a]),
         e.homography @ grid(sizes[e.a]))
        for e in edges
    ]  # fmt: skip
    params = np.stack([(to_frame[n] / to_frame[n][2, 2]).ravel()[:8] for n in names])
    free = np.array([k for k in range(params.size) if k // 8 != index[root]])
    damping, current = 1e-3, _cost(params, terms)
    for _ in range(30):
        normal, gradient = _normal(params, terms)
        inner = normal[np.ix_(free, free)]
        delta = np.zeros(params.size)
        delta[free] = np.linalg.solve(
            inner + damping * np.diag(np.diag(inner) + 1e-12), -gradient[free]
        )
        trial = params + delta.reshape(params.shape)
        cost = _cost(trial, terms)
        if cost < current:
            params, current, damping = trial, cost, damping / 10
        else:
            damping *= 10
        if np.linalg.norm(delta) < 1e-10 * (np.linalg.norm(params) + 1e-12):
            break
    return {n: np.append(params[k], 1.0).reshape(3, 3) for n, k in index.items()}


@dataclass(frozen=True)
class Settled:
    """A component after the alignment: the overlaps kept, the ones given up (with the
    residual each had then), and the quality of what stays."""

    root: str
    to_frame: dict[str, Matrix]
    edges: list[Edge]
    dropped: list[tuple[Edge, float]]
    quality: dict[str, Any]


def _worst(
    part: Sequence[str], edges: Sequence[Edge], sizes: Sizes, quality: Mapping[str, Any],
    limit: float,
) -> Edge | None:  # fmt: skip
    """The overlap to give up; None when the ones that remain to accuse hold parts together."""
    holding = {(e.a, e.b) for e in bridges(part, edges)}
    loose = {tuple(sorted((e.a, e.b))): e for e in edges if (e.a, e.b) not in holding}
    found = measure(part, edges, sizes, BUDGETS, limit)["suspects"]
    suspects = [(s["best_gap_px"], loose[(s["a"], s["b"])]) for s in found
                if (s["a"], s["b"]) in loose]  # fmt: skip
    if suspects:
        return max(suspects, key=lambda s: (s[0], -s[1].inliers, s[1].a, s[1].b))[1]
    rows = [r for r in quality["edges"] if tuple(sorted((r["a"], r["b"]))) in loose]
    worst = max(rows, key=lambda r: (r["residual_px"], r["a"], r["b"]), default=None)
    if worst is None or worst["residual_px"] <= limit:
        return None
    return loose[tuple(sorted((worst["a"], worst["b"])))]


def settle(
    part: Sequence[str], edges: Sequence[Edge], sizes: Sizes, limit: float, max_drop: float
) -> Settled:
    kept = [e for e in edges if e.a in part and e.b in part]
    allowed = int(max_drop * len(kept))
    dropped: list[tuple[Edge, float]] = []
    while True:
        root, to_frame = align(part, kept, sizes)
        quality = judge(kept, to_frame, sizes, limit)
        if quality["residual_max_px"] <= limit or len(dropped) >= allowed:
            return Settled(root, to_frame, kept, dropped, quality)
        gone = _worst(part, kept, sizes, quality, limit)
        if gone is None:
            return Settled(root, to_frame, kept, dropped, quality)
        residuals = {(r["a"], r["b"]): float(r["residual_px"]) for r in quality["edges"]}
        dropped.append((gone, residuals[(gone.a, gone.b)]))
        kept = [e for e in kept if e is not gone]
