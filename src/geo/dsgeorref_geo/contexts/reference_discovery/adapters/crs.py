"""Assessing the CRS of a reference with pyproj (EPIC-058 Lote 1, D6, REQ-CRS-005).

`assess(crs, bounds, target, declared)` names the reference's CRS by its EPSG code, checks
it against what the provider declared and against where that CRS is valid, and, when it
differs from the working CRS, builds the coordinate operation and measures a round trip
on the corners and the centre of the footprint. `assess_raster(path, target, declared)`
does the same for a raster file. The rules and the answers live in `domain.crs`.
pyproj never reaches the network here (no grid download), so the result is reproducible.
"""

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import rasterio
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from pyproj.transformer import TransformerGroup

from ..domain.crs import EPSG, CrsAssessment, accepted, blocked

MARGIN_DEG = 1.0  # a reference may run a little past its UTM zone
TOLERANCE_M = 0.01
METRES_PER_DEGREE = 111_320.0
Bounds = tuple[float, float, float, float]  # left, bottom, right, top in the CRS
NORTH_UTM, SOUTH_OFFSET = (32601, 32660), 100  # WGS 84 / UTM zone 1N..60N; nS = nN + 100


def _epsg(crs: CRS) -> str | None:
    code = crs.to_epsg(min_confidence=70)
    return None if code is None else f"EPSG:{code}"


def epsg_of(wkt: str | None) -> str | None:
    """The EPSG code of a CRS given as WKT, named by pyproj's own PROJ database, never by
    GDAL's: on Windows a PostGIS install can point GDAL at an old proj.db (PROJ_LIB), and
    then rasterio names no EPSG code at all (EPIC-058, seen on the Owner's PC)."""
    if not wkt:
        return None
    try:
        return _epsg(CRS.from_wkt(wkt))
    except CRSError:
        return None


def _points(bounds: Bounds) -> tuple[list[float], list[float]]:
    left, bottom, right, top = bounds
    xs = [left, right, right, left, (left + right) / 2]
    ys = [bottom, bottom, top, top, (bottom + top) / 2]
    return xs, ys


def _finite(values: Sequence[float]) -> bool:
    return all(math.isfinite(v) for v in values)


def _areas(crs: CRS) -> list[Any]:
    """Where the CRS is valid; a northern UTM zone also over its southern counterpart,
    since the USGS publishes every Landsat scene in the northern zone, with negative
    northings in the south (EPIC-059 Lote 5a)."""
    areas = [crs.area_of_use]
    code = crs.to_epsg()
    if code is not None and NORTH_UTM[0] <= code <= NORTH_UTM[1]:
        areas.append(CRS.from_epsg(code + SOUTH_OFFSET).area_of_use)
    return [a for a in areas if a is not None]


def _inside(crs: CRS, bounds: Bounds, margin: float) -> bool:
    areas = _areas(crs)
    to_degrees = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    lon, lat = to_degrees.transform(*_points(bounds))
    if not areas or not (_finite(lon) and _finite(lat)):
        return False
    return all(
        any(
            a.west - margin <= x <= a.east + margin and a.south - margin <= y <= a.north + margin
            for a in areas
        )
        for x, y in zip(lon, lat, strict=True)
    )


def _roundtrip_m(crs: CRS, target: CRS, bounds: Bounds) -> tuple[float, str]:
    # the best operation PROJ knows (the first of the group), named and then used both ways
    forward = TransformerGroup(crs, target, always_xy=True).transformers[0]
    back = TransformerGroup(target, crs, always_xy=True).transformers[0]
    xs, ys = _points(bounds)
    tx, ty = forward.transform(xs, ys)
    rx, ry = back.transform(tx, ty)
    if not _finite([*tx, *ty, *rx, *ry]):
        return math.inf, forward.description
    errors = []
    for x0, y0, x1, y1 in zip(xs, ys, rx, ry, strict=True):
        dx, dy = x1 - x0, y1 - y0
        if crs.is_geographic:
            dx *= METRES_PER_DEGREE * math.cos(math.radians(y0))
            dy *= METRES_PER_DEGREE
        else:
            unit = crs.axis_info[0].unit_conversion_factor or 1.0
            dx, dy = dx * unit, dy * unit
        errors.append(math.hypot(dx, dy))
    return max(errors), forward.description


def assess(
    crs: str | None,
    bounds: Bounds,
    target: str,
    declared: str | None = None,
    *,
    margin_deg: float = MARGIN_DEG,
    tolerance_m: float = TOLERANCE_M,
) -> CrsAssessment:
    """`crs`: what the reference carries (EPSG code or WKT), None when it has none."""
    if not EPSG.match(target):
        raise ValueError(f"CRS de trabalho deve ser EPSG:<código>, não {target!r}")
    if not crs:
        return blocked("missing", "a referência não tem CRS", target)
    try:
        parsed = CRS.from_user_input(crs)
    except CRSError:
        return blocked("ambiguous", "CRS da referência não reconhecido", target)
    source = _epsg(parsed)
    if source is None:
        return blocked("ambiguous", "CRS da referência sem código EPSG único", target)
    if declared is not None and declared != source:
        return blocked(
            "mismatch", f"o provider declarou {declared} e o arquivo traz {source}", target, source
        )
    parsed = CRS.from_user_input(source)  # the EPSG definition: its area and operations
    if not _finite(bounds) or not _inside(parsed, bounds, margin_deg):
        return blocked(
            "implausible", f"a área da referência não cabe onde {source} vale", target, source
        )
    if source == target:
        return accepted(source, target, None, 0.0, tolerance_m)
    error, operation = _roundtrip_m(parsed, CRS.from_user_input(target), bounds)
    return accepted(source, target, operation, error, tolerance_m)


def assess_raster(path: Path, target: str, declared: str | None = None) -> CrsAssessment:
    return assess(*raster_crs(path), target, declared)


def raster_crs(path: Path) -> tuple[str | None, Bounds]:
    """The CRS (WKT, None when absent) and the bounds of a raster file."""
    with rasterio.open(path) as src:
        crs = src.crs.to_wkt() if src.crs else None
        return crs, (src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top)
