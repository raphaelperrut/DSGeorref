"""What a raster file says of itself, for the ArtifactSet verifier (EPIC-046, SPEC-005 §30).

An independent reading of the file, in the descriptor's terms: `crs` as `EPSG:<code>`
(or the WKT when there is no code; `null` without a CRS, as a mask in photo space),
`bbox` [min x, min y, max x, max y] of the pixel edges, `shape` [rows, columns] (and bands
first when more than one), `resolution` [x, y] positive, `nodata`, `pixel_is_area` (the
`AREA_OR_POINT` tag; GeoTIFF's default is area) and `bands` with index and data type.
"""

import warnings
from pathlib import Path
from typing import Any

import rasterio
from rasterio.errors import NotGeoreferencedWarning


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
