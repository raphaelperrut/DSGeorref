"""Square reference windows for a target (EPIC-022 Lote 1), all in the reference CRS.

The side covers the target's estimated footprint times the profile factor (never below
the minimum size). Around a point it grows by twice the uncertainty, so the footprint
fits wherever the true centre lies within the radius. Over an area (sheet or box) a grid
covers the whole area with the profile overlap, ordered from the area's centre outwards
(ties: north first, then west), which is the explanation of its rank. Windows that miss
the reference entirely are dropped; the budget cap is reported, never hidden.
"""

import math
from dataclasses import dataclass

from .profile import SearchProfile
from .request import Target

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Window:
    bounds: Box
    distance_m: float  # from the centre of the prior area (0 around a point)


def side(target: Target, profile: SearchProfile) -> float:
    return max(profile.min_size_m, profile.footprint_factor * max(target.footprint_m))


def around(center: tuple[float, float], size: float, uncertainty_m: float) -> Window:
    half = size / 2 + uncertainty_m
    x, y = center
    return Window((x - half, y - half, x + half, y + half), 0.0)


def _starts(low: float, high: float, size: float, step: float) -> list[float]:
    if high - low <= size:
        return [(low + high - size) / 2]
    count = math.ceil((high - low - size) / step) + 1
    gap = (high - low - size) / (count - 1)
    return [low + i * gap for i in range(count)]


def grid(area: Box, size: float, overlap: float) -> list[Window]:
    step = size * (1 - overlap)
    xmin, ymin, xmax, ymax = area
    cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
    windows = [
        Window((x, y, x + size, y + size), math.hypot(x + size / 2 - cx, y + size / 2 - cy))
        for x in _starts(xmin, xmax, size, step)
        for y in _starts(ymin, ymax, size, step)
    ]
    return sorted(windows, key=lambda w: (round(w.distance_m, 6), -w.bounds[3], w.bounds[0]))


def touches(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def capped(windows: list[Window], reference: Box, limit: int) -> tuple[list[Window], bool]:
    """Windows that touch the reference, at most `limit`; True when some were cut."""
    usable = [w for w in windows if touches(w.bounds, reference)]
    return usable[:limit], len(usable) > limit


def grown(box: Box, margin: float) -> Box:
    """`box` with `margin` added on every side."""
    return box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
