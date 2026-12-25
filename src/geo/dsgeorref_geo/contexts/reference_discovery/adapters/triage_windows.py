"""The windows a search looks at around each MI sheet (EPIC-101, ADR-075 D18).

A narrow strip whose middle falls on the line between two sheets shows cut in both, and the
matcher sees it in neither: the 9 photos west of Campo Grande gave nothing on the two sheets
they cross and 33 points on a window of the same size centred on the line. A search around a
place already found looks at few sheets, so it also looks between them: halfway to each of the 8
neighbours. Two sheets share those windows, and each is matched once.
"""

import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

from .triage import M_LAT, M_LON, Sheet
from .triage_command import centre_of, owned

HALF_DEG = 0.25  # half a 1:100,000 sheet
STEPS = tuple((x, y) for y in (-1, 0, 1) for x in (-1, 0, 1) if (x, y) != (0, 0))
Found = dict[str, Any]


def _shifted(sheet: Sheet, x: int, y: int) -> Sheet:
    west, south, east, north = sheet["bounds"]
    dx, dy = x * HALF_DEG, y * HALF_DEG
    return {**sheet, "bounds": (west + dx, south + dy, east + dx, north + dy)}


def _from_the_sheet(found: Found, window: Sheet, sheet: Sheet) -> Found:
    """The same place, in metres around the centre of the sheet instead of the window's."""
    if not found["inliers"]:
        return found
    (lon, lat), (cx, cy) = centre_of(window), centre_of(sheet)
    here, there = (M_LON * math.cos(math.radians(v)) for v in (lat, cy))
    matrix = np.asarray(found["matrix"], np.float64)
    matrix[0] *= there / here
    matrix[:, 2] += (lon - cx) * there, (cy - lat) * M_LAT
    return {**found, "matrix": matrix.tolist()}


def best_window(
    sheet: Sheet,
    whole: Found,
    look: Callable[[Sheet], Found],
    seen: dict[tuple[float, float], Found],
    size_m: tuple[float, float],
) -> Found:
    """The best of the sheet's own window (`whole`) and the ones between it and its neighbours,
    among those that put the middle of the mosaic on this sheet."""
    best: Mapping[str, Any] = {**owned(whole, sheet, size_m), "matches": whole["matches"]}
    for x, y in STEPS:
        window = _shifted(sheet, x, y)
        lon, lat = centre_of(window)
        key = (round(lon, 3), round(lat, 3))
        if key not in seen:
            seen[key] = look(window)
        found = seen[key]
        if "problem" in found and "problem" not in best:
            best = {**best, "problem": found["problem"]}
        mine = owned(_from_the_sheet(found, window, sheet), sheet, size_m)
        if mine["inliers"] > best["inliers"]:
            kept = {k: v for k, v in best.items() if k == "problem"}
            best = {**mine, "matches": found["matches"], **kept}
    return dict(best)
