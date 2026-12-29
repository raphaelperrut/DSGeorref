"""Write the COGs of a rendered grid (EPIC-044 Lote 2, ADR-042): the raster, with its
validity as an internal mask, and the validity mask as its own COG, both from the tiled
intermediate the renderer wrote. GDAL's COG driver lays them out (IFDs before data,
overviews, block order); the validator checks the result independently.

- Raster: block and compression of the profile (DEFLATE with horizontal predictor for
  integers, or JPEG with its quality), overviews by the profile's resampling until the
  largest side is at most `overview_min_px`; the mask always DEFLATE.
- Validity file: one 8-bit band, 255 valid and 0 outside the photo, same grid, DEFLATE,
  overviews by nearest (a mask is never averaged).
- The blocks are compressed by several threads (`rendering.threads`); the bytes of the file
  are the same with any number of them.
- Tags DSGEOREF_* name the profile, the candidate, the photo and the grid kind.
"""

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import rasterio
from rasterio.shutil import copy

from ...domain import output as out
from .rendering import threads


def _options(profile: out.OutputProfile, width: int, height: int, dtype: str) -> dict[str, object]:
    cog = profile.cog
    options: dict[str, object] = {
        "BLOCKSIZE": cog.block_px,
        "COMPRESS": cog.compression,
        "OVERVIEW_RESAMPLING": out.kernels(profile).imagery_overviews.upper(),
        "OVERVIEW_COUNT": out.overview_count(width, height, cog.overview_min_px),
        "BIGTIFF": "IF_SAFER",
        "NUM_THREADS": threads(),
    }
    if cog.compression == "JPEG":
        options["QUALITY"] = cog.jpeg_quality
    elif dtype != "float32":
        options["PREDICTOR"] = 2
    return options


def write_cog(
    intermediate: Path, target: Path, profile: out.OutputProfile, tags: Mapping[str, str]
) -> None:
    with rasterio.open(intermediate, "r+") as src:
        src.update_tags(**tags)
        width, height, dtype = src.width, src.height, src.dtypes[0]
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        copy(intermediate, target, driver="COG", **_options(profile, width, height, dtype))


def write_validity(
    intermediate: Path, staging: Path, target: Path, profile: out.OutputProfile
) -> None:
    """The internal mask of `intermediate`, as its own COG at `target`."""
    with rasterio.open(intermediate) as src:
        width, height = src.width, src.height
        options = {
            "driver": "GTiff",
            "width": width,
            "height": height,
            "count": 1,
            "dtype": "uint8",
            "crs": src.crs,
            "transform": src.transform,
            "tiled": True,
            "blockxsize": profile.cog.block_px,
            "blockysize": profile.cog.block_px,
            "compress": "DEFLATE",
            "BIGTIFF": "IF_SAFER",
        }
        with rasterio.open(staging, "w", **options) as dst:
            dst.update_tags(DSGEOREF_VALIDITY="255 valid, 0 outside the photo")
            for _, window in src.block_windows(1):
                dst.write(np.asarray(src.read_masks(1, window=window), np.uint8), 1, window=window)
    cog = {
        "BLOCKSIZE": profile.cog.block_px,
        "COMPRESS": "DEFLATE",
        "OVERVIEW_RESAMPLING": out.kernels(profile).validity_overviews.upper(),
        "OVERVIEW_COUNT": out.overview_count(width, height, profile.cog.overview_min_px),
        "BIGTIFF": "IF_SAFER",
    }
    copy(staging, target, driver="COG", **cog)
