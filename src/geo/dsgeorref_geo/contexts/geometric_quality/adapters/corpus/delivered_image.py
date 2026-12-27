"""A delivered GeoTIFF seen in metres (EPIC-113 Lote 6, ADR-084).

The delivery is in EPSG:4674. While a lot runs there is also a copy in metres, which comparing the
photos uses; it leaves when the lot ends. After that, the same photo is seen in the SIRGAS 2000 /
UTM zone it is in, without writing anything.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT

GEOGRAPHIC, VALIDITY = "_georref_epsg_4674.tif", ".validity.tif"
SOUTH, NORTH = 31960, 31954  # EPSG of SIRGAS 2000 / UTM, before the number of the zone


def delivered_file(folder: Path, stem: str) -> Path | None:
    """The photo's GeoTIFF in metres, or the delivered one when it is the only."""
    for path in sorted(folder.glob(f"{stem}_georref*.tif")):
        if path.name.endswith((VALIDITY, GEOGRAPHIC)):
            continue
        with rasterio.open(path) as source:
            if source.crs is not None and source.crs.is_projected:
                return path
    only = folder / f"{stem}{GEOGRAPHIC}"
    return only if only.is_file() else None


@contextmanager
def in_metres(path: Path) -> Iterator[Any]:
    """The image open to be read in a CRS in metres, with its mask."""
    with rasterio.open(path) as source:
        if not path.name.endswith(GEOGRAPHIC):
            yield source
            return
        west, south, east, north = source.bounds
        zone = int(((west + east) / 2 + 180) // 6) + 1
        crs = f"EPSG:{(SOUTH if south + north < 0 else NORTH) + zone}"
        with WarpedVRT(source, crs=crs, resampling=Resampling.bilinear, add_alpha=True) as view:
            yield view
