"""The `gcp_selection` section of the matching profile (EPIC-052 Lote 1, ADR-045,
REQ-GCP-001; decision D3 of the Owner, 11/12/2026).

Matching-profile 1.3.0 adds `gcp_selection`, explicitly `null` for no selection (the GCPs
are then the estimator's inliers, as before):
- `grid`: the target image is cut into grid x grid cells, for coverage;
- `per_cell`: at most this many GCPs per cell, the ones with the smallest residual;
- `min_spacing`: two GCPs closer than this fraction of the target's diagonal are one place
  twice; the one with the larger residual goes (diversity);
- `max_residual_factor`: an inlier whose residual exceeds this many times the median
  inlier residual is set aside (quality);
- `max_condition`: the condition number of the normalised DLT system of the selected GCPs
  above which the set is reported as ill-conditioned (it is still exported, flagged).
Nothing is defaulted in code. The selection never changes the homography (decision D1): it
chooses and documents the final GCPs.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import integer, number

KEYS = {"grid", "per_cell", "min_spacing", "max_residual_factor", "max_condition"}


@dataclass(frozen=True)
class GcpSelectionSettings:
    grid: int
    per_cell: int
    min_spacing: float
    max_residual_factor: float
    max_condition: float


def parse_gcp_selection(record: Mapping[str, Any], where: str) -> GcpSelectionSettings:
    if set(record) != KEYS:
        raise GeoreferencingError(f"{where}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    return GcpSelectionSettings(
        grid=integer(record, "grid", where, 1, 16),
        per_cell=integer(record, "per_cell", where, 1, 1000),
        min_spacing=number(record, "min_spacing", where, 0.0, 0.25),
        max_residual_factor=number(record, "max_residual_factor", where, 1.0, 100.0),
        max_condition=number(record, "max_condition", where, 1.0, 1e12, open_low=True),
    )


def settings_document(settings: GcpSelectionSettings) -> dict[str, Any]:
    return {
        "grid": settings.grid,
        "per_cell": settings.per_cell,
        "min_spacing": settings.min_spacing,
        "max_residual_factor": settings.max_residual_factor,
        "max_condition": settings.max_condition,
    }
