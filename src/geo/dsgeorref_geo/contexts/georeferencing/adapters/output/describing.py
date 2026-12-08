"""What a raster file says of itself, for the ArtifactSet verifier and publisher (EPIC-046,
SPEC-005 §30 and §31): the geo side of the ports BC-013 is given.

An independent reading of the file, in the descriptor's terms: `crs` as `EPSG:<code>`
(or the WKT when there is no code; `null` without a CRS, as a mask in photo space),
`bbox` [min x, min y, max x, max y] of the pixel edges, `shape` [rows, columns] (and bands
first when more than one), `resolution` [x, y] positive, `nodata`, `pixel_is_area` (the
`AREA_OR_POINT` tag; GeoTIFF's default is area) and `bands` with index and data type.
"""

import warnings
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning

from .layout import layout_problems


def describe(path: Path) -> dict[str, Any]:
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path) as src,
    ):
        crs = None
        if src.crs is not None:
            code = src.crs.to_epsg()
            crs = f"EPSG:{code}" if code else src.crs.to_wkt()
        left, bottom, right, top = src.bounds
        shape = [src.height, src.width] if src.count == 1 else [src.count, src.height, src.width]
        return {
            "crs": crs,
            "bbox": [min(left, right), min(bottom, top), max(left, right), max(bottom, top)],
            "shape": shape,
            "resolution": [abs(src.res[0]), abs(src.res[1])],
            "nodata": src.nodata,
            "pixel_is_area": src.tags().get("AREA_OR_POINT", "Area").lower() == "area",
            "bands": [
                {"index": i, "data_type": src.dtypes[i - 1]} for i in range(1, src.count + 1)
            ],
        }


def compression(path: Path) -> str:
    """The compression of a TIFF, upper case (NONE when uncompressed)."""
    with rasterio.open(path) as src:
        return (src.compression.value if src.compression else "NONE").upper()


def cog_problems(path: Path) -> list[str]:
    """AVP-COG-1 layout by an independent reading: the TIFF layout from the bytes (IFDs
    before data, tiled, GDAL's ghost), square tiles and, for a raster larger than one
    tile, internal overviews, each half the previous."""
    problems = layout_problems(path)
    with rasterio.open(path) as src:
        if src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG":
            problems.append("o GDAL não reconhece o arquivo como COG")
        rows, cols = src.block_shapes[0]
        if rows != cols or rows == 1:
            problems.append("blocos não quadrados: raster sem tiles")
        levels = src.overviews(1)
        if max(src.height, src.width) > rows and not levels:
            problems.append("sem overviews internas")
        if levels != [2 ** (n + 1) for n in range(len(levels))]:
            problems.append("overviews fora da sequência 2, 4, 8…")
    return problems


def class_values(path: Path) -> list[int]:
    """The distinct values of the first band, block by block."""
    found: set[int] = set()
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path) as src,
    ):
        for _, window in src.block_windows(1):
            found.update(int(v) for v in np.unique(src.read(1, window=window)))
    return sorted(found)
