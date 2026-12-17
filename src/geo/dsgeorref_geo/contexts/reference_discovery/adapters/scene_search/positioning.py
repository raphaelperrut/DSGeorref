"""Where a scene's file says it is, approximately (EPIC-059 Lote 6a, ADR-068 D12).

A scene is positioned by its CRS and grid, or, at level 1A (SPOT World Heritage), by the
ground control points the file carries, in degrees (EPSG:4326), with no grid: its corners,
about 500 m off for SPOT 1-3. Either way the footprint, in degrees, is what the search
ranks and what the bridge grows by its buffer to cut the CBERS-4A; a file with neither
cannot be positioned and is refused.
"""

import math
import warnings
from dataclasses import dataclass
from pathlib import Path

import pyproj
import rasterio
from rasterio.errors import NotGeoreferencedWarning

from ...domain.sources import SourceError

WGS84 = "EPSG:4326"
Point = tuple[float, float]
MIN_GCPS = 3


@dataclass(frozen=True)
class Position:
    kind: str  # "grid": a CRS and a transform; "gcps": control points only
    footprint: tuple[Point, ...]  # closed ring, degrees (lon, lat)
    gcps: tuple[tuple[float, float, float, float], ...]  # (col, row, lon, lat), "gcps" only


def _ring(points: list[Point]) -> tuple[Point, ...]:
    """The points around their centre, counter-clockwise, closed."""
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    ordered = sorted(points, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    return (*ordered, ordered[0])


def _grid(raster: rasterio.DatasetReader) -> Position:
    left, bottom, right, top = raster.bounds
    to_wgs = pyproj.Transformer.from_crs(raster.crs.to_wkt(), WGS84, always_xy=True)
    w, s, e, n = to_wgs.transform_bounds(left, bottom, right, top, densify_pts=21)
    return Position("grid", ((w, s), (e, s), (e, n), (w, n), (w, s)), ())


def _control(raster: rasterio.DatasetReader, path: Path) -> Position:
    points, crs = raster.gcps
    if len(points) < MIN_GCPS or crs is None:
        raise SourceError(f"{path.name}: sem CRS nem pontos de controle")
    to_wgs = pyproj.Transformer.from_crs(crs.to_wkt(), WGS84, always_xy=True)
    found = []
    for gcp in points:
        lon, lat = to_wgs.transform(gcp.x, gcp.y)
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise SourceError(f"{path.name}: ponto de controle fora do globo")
        found.append((float(gcp.col), float(gcp.row), float(lon), float(lat)))
    return Position("gcps", _ring([(f[2], f[3]) for f in found]), tuple(found))


def position(path: Path) -> Position:
    with warnings.catch_warnings():  # a file without a grid is expected here: said below
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(path) as raster:
            if raster.crs is not None and not raster.transform.is_identity:
                return _grid(raster)
            return _control(raster, path)
