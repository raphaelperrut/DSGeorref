"""All SGV metrics of a candidate (EPIC-024 Lote 2), named as in the catalog.

A metric that cannot be computed (no homography, too few inliers, a numerical failure)
is None, never a guess; the `metrics_present` hard gate then rejects (fail-closed).
"""

import math
from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray

from . import fit_metrics as fit
from . import shape_metrics as shape
from .catalog import REVIEW_GATES
from .evidence import Evidence
from .geometry import area_of, grid, project
from .profile import SgvProfile

Matrix = NDArray[np.float64]
Values = dict[str, float | None]


def _safe(compute: Callable[[], tuple[float, ...]], names: tuple[str, ...], out: Values) -> None:
    try:
        values = compute()
    except (ArithmeticError, ValueError, np.linalg.LinAlgError):
        values = tuple(math.nan for _ in names)
    for name, value in zip(names, values, strict=True):
        out[name] = float(value) if math.isfinite(value) else None


def measure(e: Evidence, profile: SgvProfile) -> Values:
    out: Values = dict.fromkeys(REVIEW_GATES)
    h = e.homography
    if not e.estimated or h is None or len(e.inliers) < 5:
        return out
    area = area_of(e.size, profile.useful_area_border_ratio, profile.useful_area, e.terrain)
    points = grid(area, profile.jacobian_grid)
    _safe(lambda: (fit.inlier_ratio(e),), ("inlier_ratio",), out)
    _safe(
        lambda: fit.transfer_errors(e, h),
        ("transfer_error_p50_m", "transfer_error_p95_m", "transfer_error_p95_px"),
        out,
    )
    _safe(
        lambda: fit.coverage(e, area, profile.coverage_grid),
        ("coverage_hull", "coverage_cells"),
        out,
    )
    _safe(lambda: (fit.max_leverage(e),), ("max_leverage",), out)
    _safe(lambda: (fit.condition_log10(e, h),), ("condition_log10",), out)
    _safe(lambda: (fit.loo_max_shift_m(e),), ("loo_max_shift_m",), out)
    _safe(
        lambda: shape.outline(h, e),
        ("area_log_ratio", "angle_deviation_deg", "side_ratio", "aspect_deviation"),
        out,
    )
    if project(h, points)[1].all():  # past the horizon the Jacobian means nothing: None
        _safe(
            lambda: shape.jacobian_profile(h, points), ("local_scale_ratio", "anisotropy_p95"), out
        )
        _safe(lambda: (shape.nonaffine_residual_m(h, points),), ("nonaffine_residual_m",), out)
    return out
