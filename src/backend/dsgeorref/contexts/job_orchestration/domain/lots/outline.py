"""Where a photo lies on the ground, as four corners for a map (EPIC-032, ADR-083).

For looking, never for measuring. A photo is a rectangle of `width` x `height` pixels, turned
clockwise by `turn_deg` to lie north up. A photo only placed by the search has a centre and the
pixel the person said; a georeferenced one has the box of its GeoTIFF, which says how big it is.
"""

from collections.abc import Sequence
from math import cos, radians, sin
from typing import Any

METRES_PER_DEGREE = 111_320.0
CLOSE = 0.12  # how much the two sides of a box may disagree on the size of the photo
Corners = list[list[float]]
Box = tuple[float, float, float, float]


def turned(centre: tuple[float, float], sides_m: tuple[float, float], turn_deg: float) -> Corners:
    """The corners, from the upper left of the photo and clockwise, as longitude and latitude."""
    (x0, y0), (wide, tall), turn = centre, sides_m, radians(turn_deg)
    east = METRES_PER_DEGREE * max(cos(radians(y0)), 1e-6)
    found = []
    for right, down in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        x, y = right * wide / 2, down * tall / 2
        lying = x * cos(turn) - y * sin(turn), x * sin(turn) + y * cos(turn)
        found.append([round(x0 + lying[0] / east, 6), round(y0 - lying[1] / METRES_PER_DEGREE, 6)])
    return found


def probable(place: dict[str, Any], size: tuple[int, int], gsd_m: float) -> Corners:
    sides = size[0] * gsd_m, size[1] * gsd_m
    return turned((place["longitude"], place["latitude"]), sides, place.get("turn_deg", 0.0))


def located(box: Box, size: tuple[int, int], turn_deg: float | None) -> Corners:
    """Inside the box of its GeoTIFF; the box itself when the turn is not known or not right."""
    west, south, east, north = box
    centre = (west + east) / 2, (south + north) / 2
    if turn_deg is not None:
        wide = (east - west) * METRES_PER_DEGREE * cos(radians(centre[1]))
        tall = (north - south) * METRES_PER_DEGREE
        c, s = abs(cos(radians(turn_deg))), abs(sin(radians(turn_deg)))
        pixels = wide / (size[0] * c + size[1] * s), tall / (size[0] * s + size[1] * c)
        pixel = sum(pixels) / 2
        if max(pixels) - min(pixels) <= CLOSE * pixel:
            return turned(centre, (size[0] * pixel, size[1] * pixel), turn_deg)
    return [[west, north], [east, north], [east, south], [west, south]]


def around(outlines: Sequence[Corners], margin: float) -> Box | None:
    """The box that holds them all, with `margin` of its longest side to each side."""
    corners = [corner for outline in outlines for corner in outline]
    if not corners:
        return None
    west, east = min(x for x, _ in corners), max(x for x, _ in corners)
    south, north = min(y for _, y in corners), max(y for _, y in corners)
    more = margin * max(east - west, north - south)
    return (max(west - more, -180.0), max(south - more, -85.0),
            min(east + more, 180.0), min(north + more, 85.0))  # fmt: skip


def holds(box: Sequence[float], other: Sequence[float]) -> bool:
    return box[0] <= other[0] and box[1] <= other[1] and box[2] >= other[2] and box[3] >= other[3]
