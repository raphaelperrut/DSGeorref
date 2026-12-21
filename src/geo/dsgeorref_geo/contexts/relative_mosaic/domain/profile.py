"""The relative-mosaic profile (EPIC-098, ADR-073, ADR-050): how the photos are matched,
aligned, judged and rendered. Every number is the profile's; nothing is defaulted in code.

- work_scale: the photos are matched and aligned at 1/work_scale of their pixels;
- features, ratio, ransac_px, min_pair_inliers: SIFT per photo, Lowe's ratio, the MAGSAC
  threshold (work pixels) and the inliers an overlap needs to be evidence;
- min_bridge_inliers: an overlap that alone holds two parts of the graph together needs at
  least this many inliers, or the parts are split into separate mosaics (a weak bridge);
- max_edge_residual_px: after the global alignment, an overlap whose two photos disagree by
  more (median, work pixels) is drift or a broken cycle: the mosaic is refused;
- frame_margin_ratio: the frame border cut from every photo (annotations, fiducials);
- tile_px: the side of the provenance tiles (full-resolution pixels).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PROFILE_SCHEMA_VERSION = "1.0.0"
NUMBERS = {
    "work_scale": (1, 16),
    "features": (100, 100_000),
    "ratio": (0.5, 0.95),
    "ransac_px": (0.5, 20.0),
    "min_pair_inliers": (8, 10_000),
    "min_bridge_inliers": (8, 10_000),
    "max_edge_residual_px": (0.01, 500.0),
    "frame_margin_ratio": (0.0, 0.2),
    "tile_px": (256, 16_384),
}
INTEGERS = ("work_scale", "features", "min_pair_inliers", "min_bridge_inliers", "tile_px")


class MosaicError(ValueError):
    """A profile, a set of photos or a stored mosaic that breaks its contract."""


@dataclass(frozen=True)
class MosaicProfile:
    profile_id: str
    work_scale: int
    features: int
    ratio: float
    ransac_px: float
    min_pair_inliers: int
    min_bridge_inliers: int
    max_edge_residual_px: float
    frame_margin_ratio: float
    tile_px: int


def parse_profile(document: Any) -> MosaicProfile:
    where = "perfil do mosaico relativo"
    keys = {"schema_version", "profile_id", *NUMBERS}
    if (
        not isinstance(document, Mapping)
        or not keys <= set(document)
        or (set(document) - keys - {"provisional", "note"})
    ):
        raise MosaicError(f"{where}: chaves {', '.join(sorted(keys))} (e provisional, note)")
    if document["schema_version"] != PROFILE_SCHEMA_VERSION:
        raise MosaicError(f"{where}: schema_version deve ser {PROFILE_SCHEMA_VERSION}")
    values: dict[str, Any] = {}
    for name, (low, high) in NUMBERS.items():
        value = document[name]
        whole = isinstance(value, int) and not isinstance(value, bool)
        if (
            (name in INTEGERS and not whole)
            or not isinstance(value, (int, float))
            or (isinstance(value, bool) or not low <= value <= high)
        ):
            raise MosaicError(f"{where}: {name} entre {low} e {high}")
        values[name] = value
    return MosaicProfile(profile_id=str(document["profile_id"]), **values)
