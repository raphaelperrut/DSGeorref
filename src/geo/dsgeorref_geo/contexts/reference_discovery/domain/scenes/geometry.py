"""The little geometry the scene search needs (EPIC-059 Lote 1, ADR-068), on longitude and
latitude in degrees (EPSG:4326, x = longitude), with no geometry library:
- a photo's area grows by metres on the ground (degrees of latitude are taken as 111 320 m,
  and of longitude as that times the cosine of the area's middle latitude);
- the coverage of an area is measured on an n x n grid of points over it, always the same
  for the same area and n, so it is deterministic and explainable;
- a scene's footprint is a polygon ring and a point is inside it by the even-odd rule.
"""

import math
from collections.abc import Sequence

Box = tuple[float, float, float, float]  # west, south, east, north
Point = tuple[float, float]
METRES_PER_DEGREE = 111_320.0


def grow(box: Box, metres: float) -> Box:
    """The box grown by `metres` on every side."""
    if metres <= 0:
        return box
    middle = math.radians((box[1] + box[3]) / 2)
    dy = metres / METRES_PER_DEGREE
    dx = dy / max(math.cos(middle), 1e-6)
    return (box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy)


def grid(box: Box, n: int) -> tuple[Point, ...]:
    """n x n points at the centres of an n x n split of the box."""
    xs = [box[0] + (i + 0.5) * (box[2] - box[0]) / n for i in range(n)]
    ys = [box[1] + (j + 0.5) * (box[3] - box[1]) / n for j in range(n)]
    return tuple((x, y) for y in ys for x in xs)


def inside(point: Point, ring: Sequence[Point]) -> bool:
    """Even-odd rule; a ring may repeat its first point at the end."""
    x, y = point
    found = False
    for (x1, y1), (x2, y2) in zip(ring, [*ring[1:], ring[0]], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            found = not found
    return found


def union(boxes: Sequence[Box]) -> Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )
