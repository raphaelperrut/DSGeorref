"""The pyramid section of the matching profile (EPIC-047 Lote 1, ADR-044, REQ-MAT-001).

Matching-profile 1.1.0 adds `pyramid`, explicitly `null` for the single level of 1.0.0:
- `factor`: from one level to the next finer one (the coarse level is the profile's
  `working_gsd_m`);
- `finest`: `native`, the coarser of the two native GSDs (the photo's and the reference's):
  never finer than the data, and adapted to each scan (decision D1 of the Owner);
- `max_levels`: counting the coarse one; past it, the last step jumps to the finest;
- `search_radius_px`: at each finer level, a target feature is looked for only this far,
  in that level's pixels, from where the previous level's homography sends it;
- `tile_px` and `tile_overlap_px`: tiles of a finer level, balanced (tiling.py);
- `min_inliers` and `max_rmse_px`: a finer level replaces the previous one only with at
  least this many inliers and at most this residual, in its own pixels (decision D2: the
  refinement never makes a candidate worse).
Nothing is defaulted in code.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import choice, integer, number

KEYS = {
    "factor", "finest", "max_levels", "search_radius_px", "tile_px", "tile_overlap_px",
    "min_inliers", "max_rmse_px",
}  # fmt: skip


@dataclass(frozen=True)
class Pyramid:
    factor: float
    finest: str
    max_levels: int
    search_radius_px: float
    tile_px: int
    tile_overlap_px: int
    min_inliers: int
    max_rmse_px: float


def parse_pyramid(record: Mapping[str, Any], where: str, min_correspondences: int) -> Pyramid:
    if set(record) != KEYS:
        raise GeoreferencingError(f"{where}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    tile = integer(record, "tile_px", where, 256, 8192)
    return Pyramid(
        factor=number(record, "factor", where, 1.0, 4.0, open_low=True),
        finest=choice(record, "finest", where, ("native",)),
        max_levels=integer(record, "max_levels", where, 1, 6),
        search_radius_px=number(record, "search_radius_px", where, 0.0, 512.0, open_low=True),
        tile_px=tile,
        tile_overlap_px=integer(record, "tile_overlap_px", where, 0, tile // 2),
        min_inliers=integer(record, "min_inliers", where, min_correspondences),
        max_rmse_px=number(record, "max_rmse_px", where, 0.0, 100.0, open_low=True),
    )
