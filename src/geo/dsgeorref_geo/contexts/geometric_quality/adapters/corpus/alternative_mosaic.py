"""A photo's alternative reference completed with more scenes of its source (EPIC-059 Lote 6d,
ADR-068 D20, the Owner's decision of 17/12/2026).

When the chosen scene does not cover a photo with valid pixels (a catalogue footprint is the
grid's rectangle, not the data; a SPOT scene covers part of a photo), more scenes of the same
source are joined until the photo is covered whole, or none is left; the reference then
stands for the photos it covers with at least the search profile's minimum (95%), the others
are left with the coverage as the reason.
- `candidates`: the scenes the search saw of the same source, available, within its cloud
  limit, whose footprint reaches a photo not covered whole: those of the same day first (the
  same pass, the next row), then the nearest dates; at most `MAX_EXTRA`.
- `mosaic`: the pieces, each already a reference (by the recipe, and corrected by the bridge
  when needed, D21), on the first piece's CRS and resolution over the photos' area; a pixel
  comes from the first piece that has it (the chosen scene first), so a piece only fills.
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pyproj
import rasterio
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from rasterio.warp import Resampling, reproject

from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.preparing import Prepared

FULL = 0.999  # a photo covered whole (the edge of a pixel aside)
MAX_EXTRA = 3
WGS84 = "EPSG:4326"
Box = tuple[float, float, float, float]


def _bbox(ring: Iterable[Sequence[float]]) -> Box:
    points = list(ring)
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _meets(a: Box, b: Sequence[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _day(scene: Mapping[str, Any]) -> date:
    return date.fromisoformat(str(scene["datetime"])[:10])


def candidates(
    primary: Mapping[str, Any],
    scenes: Sequence[Mapping[str, Any]],
    lacking: Sequence[Sequence[float]],
    max_cloud: float,
) -> list[Mapping[str, Any]]:
    """The scenes that may complete the photos whose areas (degrees) are `lacking`."""
    found = []
    for scene in scenes:
        if scene["source_id"] != primary["source_id"] or scene["scene_id"] == primary["scene_id"]:
            continue
        cloud = scene.get("cloud")
        if scene["availability"] != "available" or (cloud is not None and cloud > max_cloud):
            continue
        if any(_meets(_bbox(scene["footprint"]), area) for area in lacking):
            found.append(scene)
    day = _day(primary)
    found.sort(key=lambda s: (_day(s) != day, abs((_day(s) - day).days),
                              s.get("cloud") or 0.0, s["scene_id"]))  # fmt: skip
    return found[:MAX_EXTRA]


def _grid(first: Any, box: Box) -> tuple[Affine, int, int]:
    """The first piece's grid (same origin, same pixel) grown over the photos' area."""
    to_crs = pyproj.Transformer.from_crs(WGS84, first.crs.to_wkt(), always_xy=True)
    left, bottom, right, top = to_crs.transform_bounds(*box, densify_pts=21)
    t = first.transform
    size_x, size_y = abs(t.a), abs(t.e)
    x0 = t.c + np.floor((left - t.c) / size_x) * size_x
    y0 = t.f - np.floor((t.f - top) / size_y) * size_y
    width = int(np.ceil((right - x0) / size_x))
    height = int(np.ceil((y0 - bottom) / size_y))
    return Affine(size_x, 0.0, float(x0), 0.0, -size_y, float(y0)), width, height


def mosaic(pieces: Sequence[Path], box: Box, out: Path) -> Prepared:
    """The pieces joined on the first one's grid over `box` (degrees); written to `out`."""
    with rasterio.open(pieces[0]) as first:
        crs = first.crs
        transform, width, height = _grid(first, box)
    joined = np.zeros((height, width), np.uint8)
    for piece in pieces:
        with rasterio.open(piece) as src:
            layer = np.zeros_like(joined)
            reproject(source=src.read(1), destination=layer, src_transform=src.transform,
                      src_crs=src.crs, src_nodata=0, dst_transform=transform, dst_crs=crs,
                      dst_nodata=0, resampling=Resampling.bilinear)  # fmt: skip
        empty = joined == 0
        joined[empty] = layer[empty]
    out.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out, "w", driver="GTiff", width=width, height=height, count=1,
                       dtype="uint8", nodata=0, compress="deflate", crs=crs,
                       transform=transform) as dst:  # fmt: skip
        dst.write(joined, 1)
    xmax, ymin = transform * (width, height)
    return Prepared(f"EPSG:{crs.to_epsg()}", abs(transform.a), width, height,
                    float((joined > 0).mean()), (transform.c, ymin, xmax, transform.f))  # fmt: skip


def coverage(path: Path, bounds: Sequence[float]) -> float:
    """The share of a photo's area (a box in degrees, its own shape in the reference's CRS,
    not the rectangle around it) the reference covers with valid pixels."""
    west, south, east, north = bounds
    steps = [float(f) for f in np.linspace(0.0, 1.0, 21)]
    ring = [(west + (east - west) * f, south) for f in steps]
    ring += [(east, south + (north - south) * f) for f in steps]
    ring += [(east - (east - west) * f, north) for f in steps]
    ring += [(west, north - (north - south) * f) for f in steps]
    with rasterio.open(path) as src:
        to_ref = pyproj.Transformer.from_crs("EPSG:4326", src.crs.to_wkt(), always_xy=True)
        xs, ys = to_ref.transform([p[0] for p in ring], [p[1] for p in ring])
        window = rasterio.windows.from_bounds(min(xs), min(ys), max(xs), max(ys),
                                              transform=src.transform)  # fmt: skip
        window = window.round_offsets().round_lengths()
        data = src.read(1, window=window, boundless=True, fill_value=0)
        shape = {"type": "Polygon", "coordinates": [list(zip(xs, ys, strict=True))]}
        inside = ~geometry_mask([shape], data.shape, src.window_transform(window))
    return float((data[inside] > 0).mean()) if inside.any() else 0.0


def max_cloud(profile: Any) -> dict[str, float]:
    """The cloud a source's scenes may have in the search's steps: the most a step allows."""
    found: dict[str, float] = {}
    for step in profile.steps:
        for source in step.sources:
            found[source] = max(found.get(source, 0.0), step.max_cloud)
    return found
