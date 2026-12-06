"""The Strong Geometric Verifier catalog (EPIC-024 Lote 1, ADR-046, REQ-SGVCAL-001..009).

One place names every gate and metric. Each metric declares its space, unit, direction
and normalization (REQ-SGVCAL-002), so no number is read without knowing what it is.

Hard gates never accept an override: one failure rejects (REQ-SGVCAL-009). Review gates
are one-sided thresholds from the SGVProfile with a gray zone: at or better than `accept`
passes, worse than `reject` rejects, in between is `reviewable`, never `accepted`.
Failure classes are the typed taxonomy of classical failures (REQ-AIE-001).

Metrics that need the output raster (introduced nodata, resampling) are declared not
applicable until the warp exists (decision 8), never counted as missing.
"""

from dataclasses import dataclass

VERIFIER_VERSION = "1.0.0"
SPACES = ("target_pixel", "reference_map", "target_footprint", "dimensionless")
DIRECTIONS = ("lower_is_better", "higher_is_better")


@dataclass(frozen=True)
class Metric:
    space: str
    unit: str
    direction: str
    normalization: str


# Hard gates, in the order they are reported. Each maps to its failure class.
HARD_GATES: dict[str, str] = {
    "metrics_present": "incomplete_metrics",  # every mandatory metric present and finite
    "model_valid": "implausible_geometry",  # invertible, not degenerate, finite conditioning
    "no_reflection": "implausible_geometry",  # orientation kept (no mirrored image)
    "no_foldover": "implausible_geometry",  # Jacobian sign constant over the useful area
    "crs_coherent": "out_of_context",  # candidate CRS = reference CRS, EPSG, metres
    "min_inliers": "insufficient_evidence",  # at least the profile's minimum
    "within_context": "out_of_context",  # footprint centre inside the context area
}

# Review gates: metric name -> (metric declaration, failure class when rejected).
REVIEW_GATES: dict[str, tuple[Metric, str]] = {
    "inlier_ratio": (
        Metric("dimensionless", "1", "higher_is_better", "inliers / candidates"),
        "insufficient_evidence",
    ),
    "transfer_error_p50_m": (
        Metric("reference_map", "m", "lower_is_better", "symmetric, median"),
        "inaccurate_fit",
    ),
    "transfer_error_p95_m": (
        Metric("reference_map", "m", "lower_is_better", "symmetric, 95th percentile"),
        "inaccurate_fit",
    ),
    "transfer_error_p95_px": (
        Metric("target_pixel", "px", "lower_is_better", "symmetric, 95th percentile"),
        "inaccurate_fit",
    ),
    "coverage_hull": (
        Metric("target_footprint", "1", "higher_is_better", "inlier convex hull / useful area"),
        "insufficient_evidence",
    ),
    "coverage_cells": (
        Metric("target_footprint", "1", "higher_is_better", "occupied grid cells / cells"),
        "insufficient_evidence",
    ),
    "max_leverage": (
        Metric("dimensionless", "1", "lower_is_better", "largest hat-matrix diagonal"),
        "insufficient_evidence",
    ),
    "condition_log10": (
        Metric("dimensionless", "log10", "lower_is_better", "normalised homography"),
        "implausible_geometry",
    ),
    "loo_max_shift_m": (
        Metric(
            "reference_map", "m", "lower_is_better", "largest footprint-corner shift, leave one out"
        ),
        "inaccurate_fit",
    ),
    "area_log_ratio": (
        Metric("dimensionless", "ln", "lower_is_better", "|ln(projected area / expected area)|"),
        "implausible_geometry",
    ),
    "angle_deviation_deg": (
        Metric("reference_map", "deg", "lower_is_better", "largest corner angle away from 90"),
        "implausible_geometry",
    ),
    "side_ratio": (
        Metric("reference_map", "1", "lower_is_better", "largest opposite-sides ratio"),
        "implausible_geometry",
    ),
    "aspect_deviation": (
        Metric("dimensionless", "1", "lower_is_better", "|projected aspect / image aspect - 1|"),
        "implausible_geometry",
    ),
    "local_scale_ratio": (
        Metric(
            "target_footprint", "1", "lower_is_better", "max / min Jacobian determinant on the grid"
        ),
        "implausible_geometry",
    ),
    "anisotropy_p95": (
        Metric(
            "target_footprint", "1", "lower_is_better", "95th percentile of singular-value ratio"
        ),
        "implausible_geometry",
    ),
    "nonaffine_residual_m": (
        Metric("reference_map", "m", "lower_is_better", "largest grid gap to the best affine"),
        "implausible_geometry",
    ),
}

NOT_APPLICABLE = ("nodata_introduced_ratio", "output_resampling")
FAILURE_CLASSES = (
    "no_candidate",  # the estimator produced no homography
    "insufficient_evidence",
    "implausible_geometry",
    "inaccurate_fit",
    "out_of_context",
    "incomplete_metrics",
)
VERDICTS = ("accepted", "reviewable", "rejected")
OUTCOMES = ("accept", "review", "reject")
