"""The quality of a relative alignment (EPIC-098, ADR-073, ADR-050, REQ-MOS-003).

The global alignment gives every photo a homography to the root's frame. Each overlap is
then checked against its own pairwise evidence: a grid on the first photo goes to the frame
directly and through the other photo; the median distance between the two is the edge's
residual (work pixels). With a spanning tree alone the cycle edges carry the drift; after
the global alignment the residuals of every edge, tree or cycle, must stay within the
profile's limit. A foldover is a photo whose frame quadrilateral is not convex or is
mirrored against the root: the homography folds it over itself.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from .graph import Edge, Matrix

GRID = 7


def grid(size: tuple[float, float]) -> Matrix:
    """A 7 x 7 grid over the inner 80% of a photo (homogeneous columns)."""
    width, height = size
    xs, ys = np.meshgrid(
        np.linspace(0.1 * width, 0.9 * width, GRID), np.linspace(0.1 * height, 0.9 * height, GRID)
    )
    stacked: Matrix = np.vstack([xs.ravel(), ys.ravel(), np.ones(GRID * GRID)]).astype(np.float64)
    return stacked


def _apply(matrix: Matrix, points: Matrix) -> Matrix:
    moved = matrix @ points
    return np.asarray(moved[:2] / moved[2], np.float64)


def residual(edge: Edge, to_frame: Mapping[str, Matrix], size: tuple[float, float]) -> float:
    points = grid(size)
    direct = _apply(to_frame[edge.a], points)
    through = _apply(to_frame[edge.b] @ edge.homography, points)
    return float(np.median(np.hypot(*(direct - through))))


def _cross(corners: Matrix) -> Matrix:
    edges = np.roll(corners, -1, axis=1) - corners
    following = np.roll(edges, -1, axis=1)
    return np.asarray(edges[0] * following[1] - edges[1] * following[0])


def folded(matrix: Matrix, size: tuple[float, float]) -> bool:
    """True when the photo's frame, sent to the mosaic, is not a convex quadrilateral with
    the photo's own orientation."""
    width, height = size
    corners = np.array([[0, width, width, 0], [0, 0, height, height], [1, 1, 1, 1]], float)
    if np.any((matrix @ corners)[2] <= 0):
        return True
    turns = _cross(_apply(matrix, corners))
    return bool(np.any(turns <= 0))


def plausible(matrix: Matrix, size: tuple[float, float], max_ratio: float) -> bool:
    """Whether an overlap can be of two photos of one lot: at the grid of the first photo the
    second one has about the same scale (within `max_ratio`, either way), and is not folded.
    Marks repeated in every scan (a number, a frame corner) can gather enough inliers for a
    homography that throws a whole photo onto one point: no lot has such a pair."""
    if folded(matrix, size):
        return False
    points = grid(size)
    moved = _apply(matrix, points)
    steps = []
    for axis in (0, 1):
        near = points.copy()
        near[axis] += 1.0
        steps.append(np.hypot(*(_apply(matrix, near) - moved)))
    scale = np.concatenate(steps)
    return bool(np.all((scale > 1 / max_ratio) & (scale < max_ratio)))


def judge(
    edges: Sequence[Edge],
    to_frame: Mapping[str, Matrix],
    sizes: Mapping[str, tuple[float, float]],
    limit: float,
) -> dict[str, Any]:
    """Per edge its residual; the worst and the median; the photos that fold; and whether
    the alignment passes (every residual within `limit`, no foldover)."""
    rows: list[dict[str, Any]] = [
        {
            "a": e.a,
            "b": e.b,
            "inliers": e.inliers,
            "residual_px": round(residual(e, to_frame, sizes[e.a]), 3),
        }
        for e in edges
    ]
    folds = sorted(n for n, m in to_frame.items() if folded(m, sizes[n]))
    values = [float(r["residual_px"]) for r in rows] or [0.0]
    worst = max(values)
    return {
        "edges": rows,
        "residual_median_px": round(float(np.median(values)), 3),
        "residual_max_px": worst,
        "folded": folds,
        "passes": worst <= limit and not folds,
    }
