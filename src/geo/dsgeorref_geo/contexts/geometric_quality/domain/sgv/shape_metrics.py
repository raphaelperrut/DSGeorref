"""Image Deformation Profile of the SGV (EPIC-024 Lote 2, REQ-QUAL-003, REQ-SGVCAL-006).

From the projected footprint (the four image corners through the homography):
- `area_log_ratio`: |ln(projected area / expected area)|, expected = (w x GSD) x (h x GSD);
- `angle_deviation_deg`: the largest corner angle away from 90 degrees;
- `side_ratio`: the largest ratio between opposite sides;
- `aspect_deviation`: |projected aspect / image aspect - 1|.
From the Jacobian on a grid over the useful area (adaptive to the photo, not global):
- determinant signs (foldover, reflection: read by the hard gates);
- `local_scale_ratio`: largest / smallest |det J|;
- `anisotropy_p95`: 95th percentile of the singular-value ratio of J;
- `nonaffine_residual_m`: the largest gap, on the grid, between the homography and the
  best affine through the same grid (what a projective model adds over an affine one).
"""

import math

import numpy as np
from numpy.typing import NDArray

from .evidence import Evidence
from .geometry import corners, jacobians, polygon_area, project

Matrix = NDArray[np.float64]


def footprint(h: Matrix, e: Evidence) -> NDArray[np.float64]:
    mapped, _ = project(h, corners(e.size))
    return mapped


def outline(h: Matrix, e: Evidence) -> tuple[float, float, float, float]:
    """(area_log_ratio, angle_deviation_deg, side_ratio, aspect_deviation)."""
    q = footprint(h, e)
    w, hgt = e.size
    expected = (w * e.gsd_m) * (hgt * e.gsd_m)
    area = polygon_area(q)
    sides = [float(np.hypot(*(q[(i + 1) % 4] - q[i]))) for i in range(4)]
    angles = []
    for i in range(4):
        a, b = q[i - 1] - q[i], q[(i + 1) % 4] - q[i]
        cos = float(np.dot(a, b) / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-12))
        angles.append(math.degrees(math.acos(max(-1.0, min(1.0, cos)))))
    ratio = max(
        max(sides[0], sides[2]) / max(min(sides[0], sides[2]), 1e-12),
        max(sides[1], sides[3]) / max(min(sides[1], sides[3]), 1e-12),
    )
    aspect = ((sides[0] + sides[2]) / max(sides[1] + sides[3], 1e-12)) / (w / hgt)
    return (
        abs(math.log(max(area, 1e-12) / expected)),
        max(abs(x - 90) for x in angles),
        ratio,
        abs(aspect - 1),
    )


def determinants(h: Matrix, points: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.asarray(np.linalg.det(jacobians(h, points)), np.float64)


def jacobian_profile(h: Matrix, points: NDArray[np.float64]) -> tuple[float, float]:
    """(local_scale_ratio, anisotropy_p95) over the grid."""
    j = jacobians(h, points)
    det = np.abs(np.linalg.det(j))
    singular = np.linalg.svd(j, compute_uv=False)
    anisotropy = singular[:, 0] / np.maximum(singular[:, 1], 1e-12)
    return float(det.max() / max(float(det.min()), 1e-12)), float(np.percentile(anisotropy, 95))


def nonaffine_residual_m(h: Matrix, points: NDArray[np.float64]) -> float:
    mapped, _ = project(h, points)
    design = np.c_[points, np.ones(len(points))]
    affine, *_ = np.linalg.lstsq(design, mapped, rcond=None)
    return float(np.hypot(*(design @ affine - mapped).T).max())
