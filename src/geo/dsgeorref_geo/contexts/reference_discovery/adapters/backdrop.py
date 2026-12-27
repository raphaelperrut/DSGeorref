"""The satellite image behind the photos of a lot, small enough for a map on the screen
(EPIC-032, ADR-083): `ops lot-backdrop --bounds W S E N --raster FILE... --out FILE.jpg`.

It reads what the lot already uses, the national Landsat mosaic or its CBERS scenes, and never
downloads anything. Where two scenes overlap, the first one given stays. The image is in the
projection of web maps (EPSG:3857), grey, stretched between the 2nd and the 98th percentile,
and never finer than the raster. For looking, never for measuring. Exit 0 written, 3 no raster
reaches the area, 1 unusable input.
"""

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.transform import from_bounds
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window
from rasterio.windows import from_bounds as window_of

WEB = "EPSG:3857"
EMPTY = 226  # what no scene covers: a light grey, like the page
OK, NOTHING, UNUSABLE = 0, 3, 1
Bounds = tuple[float, float, float, float]


def _pixel_m(src: Any, latitude: float) -> float:
    """The side of a pixel of the raster on the ground, about."""
    size = float(max(abs(src.transform.a), abs(src.transform.e)))
    return size * 111_320 * math.cos(math.radians(latitude)) if src.crs.is_geographic else size


def _grid(web: Bounds, pixel_m: float, latitude: float, longest: int) -> tuple[int, int]:
    """Width and height; a metre of the web projection is shorter on the ground."""
    west, south, east, north = web
    finest = pixel_m / math.cos(math.radians(latitude))
    side = max(finest, max(east - west, north - south) / longest)
    return max(1, round((east - west) / side)), max(1, round((north - south) / side))


def _read(path: Path, bounds: Bounds, web: Bounds, shape: tuple[int, int]) -> Any:
    """The first band over the area, as floats with NaN where there is nothing."""
    with rasterio.open(path) as src:
        here = window_of(*transform_bounds("EPSG:4326", src.crs, *bounds), src.transform)
        whole = Window(0, 0, src.width, src.height)
        try:
            window = here.intersection(whole).round_offsets().round_lengths()
        except rasterio.errors.WindowError:
            return None
        if window.width < 1 or window.height < 1:
            return None
        # decimated in the reading itself: a CBERS band is 2.4 GB and has no overviews
        shrink = max(1.0, window.width / shape[1] / 1.5, window.height / shape[0] / 1.5)
        size = max(1, round(window.height / shrink)), max(1, round(window.width / shrink))
        nodata = 0 if src.nodata is None else src.nodata
        band = src.read(1, window=window, out_shape=size, resampling=Resampling.nearest)
        values = np.where(band == nodata, np.nan, band.astype(np.float32))
        scale = rasterio.Affine.scale(window.width / size[1], window.height / size[0])
        placed = src.window_transform(window) * scale
        found = np.full(shape, np.nan, np.float32)
        reproject(values, found, src_transform=placed, src_crs=src.crs, src_nodata=np.nan,
                  dst_transform=from_bounds(*web, shape[1], shape[0]), dst_crs=WEB,
                  dst_nodata=np.nan, resampling=Resampling.bilinear)  # fmt: skip
    return found if np.isfinite(found).any() else None


def _seen(values: NDArray[np.float32]) -> NDArray[np.uint8]:
    known = np.isfinite(values)
    low, high = np.percentile(values[known], (2, 98))
    stretched = np.clip((values - low) / max(float(high - low), 1e-6), 0, 1) * 235 + 10
    seen: NDArray[np.uint8] = np.nan_to_num(stretched).astype(np.uint8)
    return seen


def draw(bounds: Bounds, rasters: Sequence[Path], out: Path, longest: int) -> dict[str, Any] | None:
    web: Bounds = transform_bounds("EPSG:4326", WEB, *bounds)
    latitude = (bounds[1] + bounds[3]) / 2
    with rasterio.open(rasters[0]) as first:
        width, height = _grid(web, _pixel_m(first, latitude), latitude, longest)
    image = np.full((height, width), EMPTY, np.uint8)
    missing = np.ones((height, width), bool)
    for path in rasters:
        found = _read(path, bounds, web, (height, width))
        if found is None:
            continue
        # each one stretched by itself: a CBERS scene and the old mosaic have nothing in common
        here = missing & np.isfinite(found)
        image[here] = _seen(found)[here]
        missing &= ~here
        if not missing.any():
            break
    if missing.all():
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    making = out.with_name(f"{out.stem}.parcial.jpg")
    with rasterio.open(making, "w", driver="JPEG", width=width, height=height, count=1,
                       dtype="uint8", quality=80) as made:  # fmt: skip
        made.write(image, 1)
    making.with_name(f"{making.name}.aux.xml").unlink(missing_ok=True)
    making.replace(out)
    extent = [round(v, 2) for v in web]
    return {"bounds": list(bounds), "extent": extent, "width": width, "height": height}


def backdrop_file(options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: bounds, raster, out, longest_px. The description goes beside the image, last:
    where it is, the image is whole."""
    out = Path(options["out"])
    try:
        west, south, east, north = (float(v) for v in options["bounds"])
        if not (-180 <= west < east <= 180 and -85 <= south < north <= 85):
            raise ValueError("--bounds é oeste sul leste norte, em graus")
        if not 64 <= int(options["longest_px"]) <= 8192 or out.suffix != ".jpg":
            raise ValueError("--longest-px entre 64 e 8192, e --out termina em .jpg")
        rasters = [Path(p) for p in options["raster"]]
        found = draw((west, south, east, north), rasters, out, int(options["longest_px"]))
    except (OSError, ValueError, TypeError, RasterioError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    if found is None:
        return {"ok": False, "problems": ["nenhuma imagem cobre a área"]}, NOTHING
    out.with_suffix(".json").write_text(json.dumps(found) + "\n", encoding="utf-8")
    return {"ok": True, "written": str(out), **found}, OK
