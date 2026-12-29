"""Render a photo onto its output grids (EPIC-044 Lote 2, ADR-042, REQ-ART-002, REQ-RAS-001).

Each grid is rendered straight from the original photo, in one resampling: for every
output pixel, its centre goes (for the delivery grid, through UTM) to the photo by the
exact inverse homography, and the photo is sampled there (cv2.remap, the profile's
imagery resampling). No polynomial approximation, no raster reprojected twice.

- The original is opened read-only, and its SHA-256 is checked before and after: it must
  be the photo the homography was estimated on, and it never changes.
- Every band and colour interpretation of the photo is kept, at its data type (8 or 16
  bits, or float32; JPEG only for 8 bits).
- Validity: an output pixel is valid where its centre falls on the photo, margins
  included. Outside, the bands are 0 and the mask says invalid; there is no nodata value,
  because 0 is a valid grey in the photo. The mask is written inside the COG and as its
  own file (`*.validity.tif`, 255 valid, 0 outside), on the same grid.
- Work goes by strips of rows (one row of the file's blocks), so memory stays bounded
  whatever the output size. Each strip is cut into small pieces, sampled by several threads
  of the same photo: every output pixel depends only on its own position, so the result is
  the same with any number of threads.
"""

import hashlib
import os
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.errors import NotGeoreferencedWarning
from rasterio.windows import Window

from ...domain import homography as hg
from ...domain import output as out

Locate = Callable[[NDArray[np.float64], NDArray[np.float64]], tuple[Any, Any]]

CHUNK = 1 << 20
PIECE_PIXELS = 1 << 16
MAX_THREADS = 12
CV2_LIMIT = 32767
DTYPES = ("uint8", "uint16", "float32")
INTERPOLATION = {
    "nearest": cv2.INTER_NEAREST,
    "bilinear": cv2.INTER_LINEAR,
    "cubic": cv2.INTER_CUBIC,
    "lanczos": cv2.INTER_LANCZOS4,
}


class InputChanged(hg.GeoreferencingError):
    """The photo is missing or is not the one the homography was estimated on."""


@dataclass(frozen=True)
class Photo:
    bands: NDArray[np.generic]  # (count, height, width)
    dtype: str
    colorinterp: tuple[object, ...]

    @property
    def size(self) -> tuple[int, int]:
        return int(self.bands.shape[2]), int(self.bands.shape[1])


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_photo(path: Path, sha256: str, profile: out.OutputProfile) -> Photo:
    """The photo's bands, refused unless it is the registered one and renderable."""
    if not path.is_file():
        raise InputChanged(f"foto ausente: {path.name}")
    if file_sha256(path) != sha256:
        raise InputChanged(f"foto com SHA-256 diferente do registrado: {path.name}")
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path) as src,
    ):
        dtype, interp = str(src.dtypes[0]), tuple(src.colorinterp)
        if len(set(src.dtypes)) != 1 or dtype not in DTYPES:
            raise hg.GeoreferencingError(f"tipo de dado não renderizável: {src.dtypes}")
        if max(src.width, src.height) >= CV2_LIMIT:
            raise hg.GeoreferencingError("foto maior que 32767 pixels num lado")
        bands = src.read()
    if profile.cog.compression == "JPEG" and (dtype != "uint8" or len(bands) not in (1, 3)):
        raise hg.GeoreferencingError("JPEG só para 8 bits com 1 ou 3 bandas: use DEFLATE")
    return Photo(bands, dtype, interp)


def sample(
    photo: Photo,
    grid: out.Grid,
    homography: hg.Homography,
    rows: tuple[int, int],
    resampling: str,
    to_technical: out.Transform | None = None,
    locate: Locate | None = None,
) -> tuple[NDArray[np.generic], NDArray[np.uint8]]:
    """The bands and the validity mask (255/0) of output rows [rows[0], rows[1]);
    `locate` (the orthophoto, EPIC-111 Lote 4) replaces the inverse homography."""
    columns = np.arange(grid.width, dtype=float)[None, :]
    lines = np.arange(rows[0], rows[1], dtype=float)[:, None]
    columns, lines = np.broadcast_arrays(columns, lines)
    if locate is None:
        x, y = out.source_positions(grid, homography, columns, lines, to_technical)
    else:
        x, y = locate(columns, lines)
    valid = out.inside(x, y, photo.size) & np.isfinite(x) & np.isfinite(y)
    # cv2.remap samples at pixel centres (0, 0); the photo's space has corner origin.
    map_x = np.where(valid, x - 0.5, -1.0).astype(np.float32)
    map_y = np.where(valid, y - 0.5, -1.0).astype(np.float32)
    flag = INTERPOLATION[resampling]
    bands = np.stack(
        [
            cv2.remap(band, map_x, map_y, flag, borderMode=cv2.BORDER_REPLICATE)
            for band in photo.bands
        ]
    )
    bands[:, ~valid] = 0
    return bands, np.where(valid, 255, 0).astype(np.uint8)


def threads() -> int:
    """One processor is left for the rest of the computer."""
    return max(1, min(MAX_THREADS, (os.cpu_count() or 1) - 1))


def strips(first: int, last: int, step: int) -> list[tuple[int, int]]:
    return [(r, min(r + step, last)) for r in range(first, last, step)]


def write_intermediate(
    path: Path,
    photo: Photo,
    grid: out.Grid,
    homography: hg.Homography,
    profile: out.OutputProfile,
    to_technical: out.Transform | None = None,
    locate: Locate | None = None,
) -> int:
    """A tiled GeoTIFF with the internal mask (the COG's source); returns valid pixels."""
    block = profile.cog.block_px
    options = {
        "driver": "GTiff",
        "width": grid.width,
        "height": grid.height,
        "count": len(photo.bands),
        "dtype": photo.dtype,
        "crs": grid.crs,
        "transform": rasterio.Affine(*_affine(grid)),
        "tiled": True,
        "blockxsize": block,
        "blockysize": block,
        "compress": "DEFLATE",
        "ZLEVEL": 1,  # it is read once, by the COG, and deleted
        "NUM_THREADS": threads(),
        "BIGTIFF": "IF_SAFER",
    }
    valid_pixels = 0
    piece = max(1, PIECE_PIXELS // grid.width)
    kernel = out.kernels(profile).imagery

    def work(rows: tuple[int, int]) -> tuple[NDArray[np.generic], NDArray[np.uint8]]:
        return sample(photo, grid, homography, rows, kernel, to_technical, locate)

    with (
        ThreadPoolExecutor(threads()) as pool,
        rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),
        rasterio.open(path, "w", **options) as dst,
    ):
        dst.colorinterp = photo.colorinterp
        for first, last in strips(0, grid.height, block):
            made = list(pool.map(work, strips(first, last, piece)))
            bands = np.concatenate([b for b, _ in made], axis=1)
            mask = np.concatenate([m for _, m in made], axis=0)
            window = Window(0, first, grid.width, last - first)
            dst.write(bands, window=window)
            dst.write_mask(mask, window=window)
            valid_pixels += int(np.count_nonzero(mask))
    return valid_pixels


def _affine(grid: out.Grid) -> tuple[float, float, float, float, float, float]:
    x0, px, _, y0, _, py = grid.geotransform()
    return px, 0.0, x0, 0.0, py, y0
