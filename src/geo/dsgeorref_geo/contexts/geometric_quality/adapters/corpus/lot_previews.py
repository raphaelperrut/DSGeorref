"""Small pictures of the delivered photos, to look at (EPIC-102 Lote 2, ADR-078 D4): one JPEG per
photo, from its technical GeoTIFF, white outside the photo. Each has a world file and its CRS
beside it, so it opens in its place in a GIS. For looking, not for measuring.
"""

from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import Affine

VALIDITY = ".validity.tif"
GEOGRAPHIC = "_georref_epsg_4674.tif"


def _technical(final: Path) -> list[Path]:
    """The projected GeoTIFF of each photo; the geographic one if it is the only."""
    found: dict[str, Path] = {}
    for path in sorted(final.glob("*_georref_epsg_*.tif")):
        if path.name.endswith(VALIDITY):
            continue
        name = path.name.split("_georref_epsg_")[0]
        if name not in found or found[name].name.endswith(GEOGRAPHIC):
            found[name] = path
    return list(found.values())


def _preview(path: Path, out: Path, longest_px: int, quality: int) -> None:
    with rasterio.open(path) as src:
        shrink = max(1.0, max(src.width, src.height) / longest_px)
        height, width = max(1, round(src.height / shrink)), max(1, round(src.width / shrink))
        bands = [1, 2, 3] if src.count >= 3 else [1]
        shape = (len(bands), height, width)
        pixels = src.read(bands, out_shape=shape, resampling=Resampling.average)
        mask = src.dataset_mask(out_shape=(height, width), resampling=Resampling.nearest)
        profile: dict[str, Any] = {
            "driver": "JPEG", "width": width, "height": height, "count": len(bands),
            "dtype": "uint8", "crs": src.crs, "quality": quality, "worldfile": True,
            "transform": src.transform * Affine.scale(src.width / width, src.height / height),
        }  # fmt: skip
    pixels = np.where(mask[None] > 0, pixels, 255).astype(np.uint8)
    with rasterio.open(out, "w", **profile) as made:
        made.write(pixels)


def previews(final: Path, out: Path, longest_px: int, quality: int) -> list[str]:
    """Writes them in `out`, a new folder; the ones that did not come out."""
    out.mkdir(parents=True)
    failed = []
    for path in _technical(final):
        name = path.name.split("_georref_epsg_")[0]
        try:
            _preview(path, out / f"{name}.jpg", longest_px, quality)
        except (OSError, ValueError, rasterio.errors.RasterioError) as error:
            failed.append(f"{name}: {type(error).__name__}")
    return failed
