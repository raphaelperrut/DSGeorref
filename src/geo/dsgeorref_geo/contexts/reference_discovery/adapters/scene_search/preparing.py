"""A chosen scene made a reference raster by its source's recipe (EPIC-059 Lote 3, ADR-068 D7).

`prepare(paths, recipe, box, out)`: `paths` are the files of the recipe's bands (the scene's
own file first when it is one of them), all on the same grid; `box` is the area to keep,
degrees (west, south, east, north). The bands are read inside the box (in the scene's CRS,
never resampled), a pixel is valid when every band is, the grey is the weighted sum and is
stretched between the recipe's percentiles of the valid pixels to 1..255; 0 is nodata.
The bounds of what is written are the window of the pairs matched against it.
Written as a one-band uint8 GeoTIFF in the scene's CRS (an EPSG code), at its resolution.
A scene in a geographic CRS (the Owner's Brazil-wide MSS mosaic, EPSG:4674) is the exception:
its part is carried, bilinear, to the working CRS of the box (EPIC-093: SIRGAS 2000 / UTM, the
least distorted zone, chosen by the CRS selection and written beside the raster as
`<file>.crs-selection.json`), at the square pixel that keeps its resolution, since what uses a
reference measures it in metres.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyproj
import rasterio
from numpy.typing import NDArray
from rasterio.crs import CRS
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, calculate_default_transform, reproject
from rasterio.windows import Window, from_bounds

from ...domain.scenes import SceneError
from ...domain.scenes.recipes import Recipe
from ..crs_selection import load_profile, select_working

Box = tuple[float, float, float, float]
WGS84 = "EPSG:4326"
MIN_SIDE = 16
CRS_PROFILE = Path(__file__).resolve().parents[7] / "infra/crs-profiles/crs-de-trabalho-0.1.0.json"


@dataclass(frozen=True)
class Prepared:
    crs: str
    gsd_m: float
    width: int
    height: int
    valid_fraction: float
    bounds: tuple[float, float, float, float]  # xmin, ymin, xmax, ymax, the scene's CRS


def _window(src: rasterio.DatasetReader, box: Box) -> Window:
    if src.crs is None or src.crs.to_epsg() is None:
        raise SceneError("cena sem CRS EPSG")
    to_scene = pyproj.Transformer.from_crs(WGS84, src.crs.to_wkt(), always_xy=True)
    left, bottom, right, top = to_scene.transform_bounds(*box, densify_pts=21)
    full = Window(0, 0, src.width, src.height)
    try:
        window = from_bounds(left, bottom, right, top, transform=src.transform)
        window = window.round_offsets().round_lengths().intersection(full)
    except rasterio.errors.WindowError as error:
        raise SceneError("a cena não cobre a área das fotos") from error
    if window.width < MIN_SIDE or window.height < MIN_SIDE:
        raise SceneError("a cena não cobre a área das fotos")
    return window


def _read(paths: list[Path], recipe: Recipe, box: Box) -> tuple[NDArray[np.float64], Any]:
    with rasterio.open(paths[0]) as first:
        window = _window(first, box)
        grid = (first.crs, first.transform, first.width, first.height)
        profile = {
            "crs": first.crs,
            "transform": first.window_transform(window),
            "width": int(window.width),
            "height": int(window.height),
        }
    total = np.zeros((profile["height"], profile["width"]), np.float64)
    valid = np.ones_like(total, dtype=bool)
    for path, band in zip(paths, recipe.bands, strict=True):
        with rasterio.open(path) as src:
            if (src.crs, src.transform, src.width, src.height) != grid:
                raise SceneError(f"{path.name}: banda em outra grade que a da cena")
            if band.band > src.count:
                raise SceneError(f"{path.name}: não tem a banda {band.band}")
            data = src.read(band.band, window=window, masked=True)
        valid &= ~np.ma.getmaskarray(data)
        total += band.weight * data.filled(0).astype(np.float64)
    return np.where(valid, total, np.nan), profile


def working_crs(box: Box) -> tuple[CRS, dict[str, Any]]:
    """The working CRS of the box (degrees), chosen and explained by the CRS selection
    (EPIC-093, ADR-072): SIRGAS 2000 / UTM, the least distorted zone; SceneError when no
    zone serves the box."""
    profile = load_profile(CRS_PROFILE)
    area = dict(zip(("west", "south", "east", "north"), box, strict=True))
    selection = select_working(area, profile)
    if selection["working"] is None:
        raise SceneError(f"nenhum CRS de trabalho para a área: {selection['reason']}")
    return CRS.from_user_input(selection["working"]["crs"]), selection


def _projected(
    grey: NDArray[np.float64], profile: dict[str, Any], box: Box
) -> tuple[NDArray[np.float64], dict[str, Any]]:
    """`grey` as it is, or on the working CRS of `box` when its CRS is geographic (the
    selection goes with the profile, to be written beside the raster)."""
    crs = profile["crs"]
    if not crs.is_geographic:
        return grey, profile
    target, selection = working_crs(box)
    height, width = grey.shape
    bounds = array_bounds(height, width, profile["transform"])
    west, south, east, north = bounds[0], bounds[1], bounds[2], bounds[3]
    transform, new_width, new_height = calculate_default_transform(
        crs, target, width, height, west, south, east, north
    )
    out = np.full((int(new_height), int(new_width)), np.nan)
    reproject(source=grey, destination=out, src_transform=profile["transform"], src_crs=crs,
              src_nodata=np.nan, dst_transform=transform, dst_crs=target, dst_nodata=np.nan,
              resampling=Resampling.bilinear)  # fmt: skip
    return out, {"crs": target, "transform": transform, "width": int(new_width),
                 "height": int(new_height), "selection": selection}  # fmt: skip


def stretch(grey: NDArray[np.float64], recipe: Recipe) -> NDArray[np.uint8]:
    valid = ~np.isnan(grey)
    if not valid.any():
        raise SceneError("nenhum pixel válido na área das fotos")
    low, high = np.percentile(grey[valid], recipe.stretch)
    span = high - low if high > low else 1.0
    scaled = np.clip((grey - low) / span, 0, 1) * 254 + 1
    out = np.zeros(grey.shape, np.uint8)
    out[valid] = np.rint(scaled[valid]).astype(np.uint8)
    return out


def prepare(paths: list[Path], recipe: Recipe, box: Box, out: Path) -> Prepared:
    grey, profile = _projected(*_read(paths, recipe, box), box)
    selection = profile.pop("selection", None)
    image = stretch(grey, recipe)
    out.parent.mkdir(parents=True, exist_ok=True)
    if selection is not None:  # why this CRS (crs-selection 1.0.0), beside the raster
        sidecar = out.with_name(out.name + ".crs-selection.json")
        sidecar.write_text(json.dumps(selection, indent=2, ensure_ascii=False) + "\n", "utf-8")
    with rasterio.open(
        out, "w", driver="GTiff", count=1, dtype="uint8", nodata=0, compress="deflate",
        **profile,
    ) as dst:  # fmt: skip
        dst.write(image, 1)
    transform = profile["transform"]
    w, h = profile["width"], profile["height"]
    xs, ys = (
        (transform.c, transform.c + w * transform.a),
        (transform.f, transform.f + h * transform.e),
    )
    return Prepared(
        f"EPSG:{profile['crs'].to_epsg()}",
        float(max(abs(transform.a), abs(transform.e))),
        profile["width"],
        profile["height"],
        float((image > 0).mean()),
        (min(xs), min(ys), max(xs), max(ys)),
    )
