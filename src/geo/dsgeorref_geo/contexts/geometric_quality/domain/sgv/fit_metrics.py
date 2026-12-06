"""Fit metrics of the SGV (EPIC-024 Lote 2): evidence, error, coverage and stability.

- `inlier_ratio`: inliers / putative correspondences.
- symmetric transfer error (REQ-SGVCAL-003): per inlier, the forward error in metres and
  the backward error in target pixels; each is made symmetric by averaging it with the
  other direction converted through the local scale (sqrt|det J|) at that point; the
  distribution is robust (median, 95th percentile).
- coverage (REQ-SGVCAL-004): the inliers' convex hull over the useful area, the share of
  grid cells holding an inlier, and the largest leverage (hat-matrix diagonal of the
  affine design), which grows when a few points carry the fit.
- `condition_log10` (REQ-SGVCAL-005): condition number of the homography between
  normalised frames (image to [-1, 1], map centred on the footprint and scaled to it).
- `loo_max_shift_m`: refit without each inlier in turn (algebraic least squares between
  frames normalised on the whole set) and report the largest shift of a footprint corner
  against the fit with every inlier, in metres.
"""

import numpy as np
from numpy.typing import NDArray

from ..corpus.truth import normaliser
from .evidence import Evidence
from .geometry import convex_hull, corners, jacobians, polygon_area, project

Matrix = NDArray[np.float64]


def inlier_ratio(e: Evidence) -> float:
    return len(e.inliers) / e.candidates if e.candidates else 0.0


def transfer_errors(e: Evidence, h: Matrix) -> tuple[float, float, float]:
    """(p50 metres, p95 metres, p95 pixels), symmetric."""
    src, dst = e.inliers[:, :2], e.inliers[:, 2:]
    forward, _ = project(h, src)
    backward, _ = project(np.linalg.inv(h), dst)
    f_m = np.hypot(*(forward - dst).T)
    b_px = np.hypot(*(backward - src).T)
    scale = np.sqrt(np.abs(np.linalg.det(jacobians(h, src))))
    sym_m = (f_m + b_px * scale) / 2
    sym_px = (b_px + f_m / scale) / 2
    return (
        float(np.median(sym_m)),
        float(np.percentile(sym_m, 95)),
        float(np.percentile(sym_px, 95)),
    )


def coverage(
    e: Evidence, area: tuple[float, float, float, float], cells: int
) -> tuple[float, float]:
    """(hull share of the useful area, occupied cells share)."""
    x0, y0, x1, y1 = area
    src = e.inliers[:, :2]
    inside = src[(src[:, 0] >= x0) & (src[:, 0] <= x1) & (src[:, 1] >= y0) & (src[:, 1] <= y1)]
    hull = convex_hull(inside)
    hull_share = polygon_area(hull) / ((x1 - x0) * (y1 - y0)) if len(hull) else 0.0
    cx = np.clip(((inside[:, 0] - x0) / (x1 - x0) * cells).astype(int), 0, cells - 1)
    cy = np.clip(((inside[:, 1] - y0) / (y1 - y0) * cells).astype(int), 0, cells - 1)
    occupied = len(set(zip(cx.tolist(), cy.tolist(), strict=True)))
    return min(hull_share, 1.0), occupied / cells**2


def max_leverage(e: Evidence) -> float:
    src = e.inliers[:, :2]
    design = np.c_[(src - src.mean(axis=0)) / max(float(src.std()), 1e-12), np.ones(len(src))]
    hat = design @ np.linalg.pinv(design.T @ design) @ design.T
    return float(np.max(np.diag(hat)))


def condition_log10(e: Evidence, h: Matrix) -> float:
    w, hgt = e.size
    image = np.array([[2 / w, 0, -1], [0, 2 / hgt, -1], [0, 0, 1]])
    mapped, _ = project(h, corners(e.size))
    centre, extent = mapped.mean(axis=0), max(float(np.ptp(mapped, axis=0).max()), 1e-12) / 2
    world = np.array(
        [[1 / extent, 0, -centre[0] / extent], [0, 1 / extent, -centre[1] / extent], [0, 0, 1]]
    )
    normalised = world @ h @ np.linalg.inv(image)
    return float(np.log10(np.linalg.cond(normalised)))


def _design(e: Evidence) -> tuple[Matrix, Matrix, Matrix]:
    """The DLT rows of every inlier between frames normalised once on the whole set."""
    src, dst = e.inliers[:, :2], e.inliers[:, 2:]
    ts, td = normaliser(src), normaliser(dst)
    a = (np.c_[src, np.ones(len(src))] @ ts.T)[:, :2]
    b = (np.c_[dst, np.ones(len(dst))] @ td.T)[:, :2]
    x, y, u, v = a[:, 0], a[:, 1], b[:, 0], b[:, 1]
    zero, one = np.zeros_like(x), np.ones_like(x)
    first = np.stack([-x, -y, -one, zero, zero, zero, u * x, u * y, u], axis=1)
    second = np.stack([zero, zero, zero, -x, -y, -one, v * x, v * y, v], axis=1)
    return np.stack([first, second], axis=1), ts, td  # (n, 2, 9)


def loo_max_shift_m(e: Evidence) -> float:
    """Each refit drops one inlier's two rows from the normal matrix: one 9x9 eigen
    problem per inlier instead of a full DLT, so thousands of inliers stay fast."""
    rows, ts, td = _design(e)
    per_point = np.einsum("nri,nrj->nij", rows, rows)
    full = per_point.sum(axis=0)
    _, vectors = np.linalg.eigh(np.concatenate([full[None], full[None] - per_point]))
    h = np.linalg.inv(td) @ vectors[:, :, 0].reshape(-1, 3, 3) @ ts
    h = h / h[:, 2:3, 2:3]
    box = np.c_[corners(e.size), np.ones(4)].T
    mapped = h @ box
    xy = mapped[:, :2] / mapped[:, 2:3]  # (n + 1, 2, 4)
    return float(np.hypot(*(xy[1:] - xy[:1]).transpose(1, 0, 2)).max())
