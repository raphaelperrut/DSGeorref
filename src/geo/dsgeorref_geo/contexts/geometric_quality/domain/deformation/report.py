"""The numbers of a heat map and the notice (EPIC-038, ADR-094 D3, REQ-QUAL-005). The summary
comes from the very cells and points that are drawn, so one never says what the other does not.

The notice uses the limits the verifier already had for the shape of a photo: one of its
measures out of `accept`, or the same scale measure taken on what made the GeoTIFF. Over terrain the
scale of a cell also follows the slope it lies on, so the largest and the smallest are the ones of
90% of the photo: a cliff is not a deformation of the photo. It explains; the verdict was given
before, and does not change.
"""

from collections.abc import Mapping
from typing import Any

import numpy as np

from .field import Field

VERSION = "1.0.0"
SHAPE = ("area_log_ratio", "angle_deviation_deg", "side_ratio", "aspect_deviation",
         "local_scale_ratio", "anisotropy_p95", "nonaffine_residual_m")  # fmt: skip
SCALE = "local_scale_ratio"
ENDS = (5, 95)  # percentiles


def _of(values: Any, percentile: float) -> float | None:
    known = values[np.isfinite(values)]
    return round(float(np.percentile(known, percentile)), 2) if len(known) else None


def scale_ratio(field: Field) -> float:
    """Largest over smallest area scale of 90% of the photo."""
    low, high = np.percentile(1 + field.stretch_pct[field.inside] / 100, ENDS)
    return round(float((high / low) ** 2), 4)


def summary(field: Field) -> dict[str, Any]:
    cells = int(field.inside.sum())
    measured = int(np.isfinite(field.precision_m).sum())
    return {
        "pixel_m": round(field.gsd_m, 4),
        "stretch_min_pct": _of(field.stretch_pct, 0),
        "stretch_max_pct": _of(field.stretch_pct, 100),
        "scale_ratio": scale_ratio(field),
        "precision_p50_m": _of(field.errors_m, 50),
        "precision_p95_m": _of(field.errors_m, 95),
        "precision_worst_cell_m": _of(field.precision_m, 100),
        "points": int(np.isfinite(field.errors_m).sum()),
        "cells": cells,
        "cells_without_measure": cells - measured,
    }


def flags(field: Field, gates: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """`gates`: the review gates of the verdict of the photo."""
    shape = {g["name"]: g for g in gates if g["name"] in SHAPE}
    found = {
        name: {"measure": name, "value": g["value"], "limit": g["accept"]}
        for name, g in shape.items()
        if g["outcome"] != "accept"
    }
    ratio = scale_ratio(field)
    if SCALE in shape and ratio > shape[SCALE]["accept"]:
        found[SCALE] = {"measure": SCALE, "value": ratio, "limit": shape[SCALE]["accept"]}
    return [found[name] for name in SHAPE if name in found]
