"""The regions of the margin where a photo has text or marks (EPIC-048 Lote 1,
REQ-MTD-001): `marginal-regions` 1.0.0.

Only the margins: a region is a group of pixels the analysis mask calls
`marginal_metadata` (EPIC-045), never terrain, so a note written on the terrain itself is
never read. Marks close to each other (the letters of one label) are one region. Each
region has an id (`r001`, in reading order: top, right, bottom, left, then along the
side), its box in photo pixels (corner origin, end exclusive), the side of the photo it
is on, whether it is wider than tall (`horizontal`) or not (`vertical`: text along the
left or right margin often runs upwards) and the crop cut for it (PNG, SHA-256).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError

REGIONS_SCHEMA_VERSION = "1.0.0"
SIDES = ("top", "right", "bottom", "left")
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class RegionSettings:
    working_px: int = 2400  # largest side of the photo while grouping
    join_px: int = 6  # marks closer than this (working pixels) are one region
    pad_px: int = 4  # added around each region (working pixels)
    min_area_px: int = 12  # smaller groups (working pixels) are dust

    def record(self) -> dict[str, int]:
        return {
            "working_px": self.working_px,
            "join_px": self.join_px,
            "pad_px": self.pad_px,
            "min_area_px": self.min_area_px,
        }


def side_of(box: Box, width: int, height: int) -> str:
    """The side of the photo nearest to the box."""
    x0, y0, x1, y1 = box
    gaps = {"top": y0, "right": width - x1, "bottom": height - y1, "left": x0}
    return min(SIDES, key=lambda side: gaps[side])


def orientation(box: Box) -> str:
    x0, y0, x1, y1 = box
    return "horizontal" if x1 - x0 >= y1 - y0 else "vertical"


def reading_order(boxes: Sequence[Box], width: int, height: int) -> list[Box]:
    """Top left to right, right top to bottom, bottom right to left, left bottom to top."""

    def key(box: Box) -> tuple[int, int]:
        side = side_of(box, width, height)
        x0, y0, x1, y1 = box
        along = {"top": x0, "right": y0, "bottom": width - x1, "left": height - y1}
        return SIDES.index(side), along[side]

    return sorted(boxes, key=key)


def regions_document(
    photo: Mapping[str, Any],
    mask_sha256: str,
    settings: RegionSettings,
    scale: float,
    regions: list[dict[str, Any]],
) -> dict[str, Any]:
    width, height = int(photo["width"]), int(photo["height"])
    for region in regions:
        x0, y0, x1, y1 = region["box"]
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise GeoreferencingError(f"região {region['id']} fora da foto")
    return {
        "schema_version": REGIONS_SCHEMA_VERSION,
        "photo": {k: photo[k] for k in ("sha256", "width", "height")},
        "mask_sha256": mask_sha256,
        "settings": settings.record(),
        "scale": round(scale, 6),
        "regions": regions,
    }
