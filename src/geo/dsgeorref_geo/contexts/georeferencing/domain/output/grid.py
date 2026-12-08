"""Output grids (EPIC-044 Lote 1, ADR-042, REQ-RAS-002): extent, alignment and pixel anchor
explicit, and no half-pixel shift.

A `Grid` is north-up, pixel as area: (x0, y0) is the top-left corner of the first pixel,
pixel (column c, row r) covers [x0 + c*px, x0 + (c+1)*px] x [y0 - (r+1)*py, y0 - r*py], and
its centre is (x0 + (c+0.5)*px, y0 - (r+0.5)*py). The geotransform is GDAL's
(x0, px, 0, y0, 0, -py). The photo's pixel space is the homography's (ADR-041): column and
row with the origin at the top-left corner of the first pixel, so photo pixel (i, j) has
its centre at (i + 0.5, j + 0.5). Corners map to corners and centres to centres: nothing
moves by half a pixel anywhere in the chain.

A grid is snapped outward to multiples of its pixel size, so it always contains the
footprint it was made for and two grids of the same pixel size are aligned.
"""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..homography.errors import GeoreferencingError
from ..homography.spaces import Homography

Array = NDArray[np.float64]
Transform = Callable[[Array, Array], tuple[Array, Array]]
EPS = 1e-9
TINY = 1e-12
EDGE = 0.5  # photo pixels, see inside()


class OutputRefused(GeoreferencingError):
    """A valid homography the output profile cannot render (horizon, resampling bounds)."""


@dataclass(frozen=True)
class Grid:
    crs: str
    x0: float
    y0: float
    pixel_x: float
    pixel_y: float
    width: int
    height: int

    def geotransform(self) -> list[float]:
        return [self.x0, self.pixel_x, 0.0, self.y0, 0.0, -self.pixel_y]

    def centres(self, columns: Array, rows: Array) -> tuple[Array, Array]:
        x = self.x0 + (np.asarray(columns, float) + 0.5) * self.pixel_x
        y = self.y0 - (np.asarray(rows, float) + 0.5) * self.pixel_y
        return x, y

    def bounds(self) -> tuple[float, float, float, float]:
        right = self.x0 + self.width * self.pixel_x
        return self.x0, self.y0 - self.height * self.pixel_y, right, self.y0


def grid_from(section: Mapping[str, Any]) -> Grid:
    """A grid as an output-grid document states it (geotransform, width, height)."""
    x0, pixel_x, _, y0, _, pixel_y = (float(v) for v in section["geotransform"])
    if pixel_x <= 0 or pixel_y >= 0:
        raise GeoreferencingError("grade de saída: pixel deve ser positivo e norte para cima")
    width, height = int(section["width"]), int(section["height"])
    return Grid(str(section["crs"]), x0, y0, pixel_x, -pixel_y, width, height)


def snapped(crs: str, xs: Array, ys: Array, pixel_x: float, pixel_y: float) -> Grid:
    """The smallest grid aligned to multiples of the pixel that contains every point."""
    if not (np.all(np.isfinite(xs)) and np.all(np.isfinite(ys))):
        raise OutputRefused("pegada com coordenadas não finitas")
    left = math.floor(float(np.min(xs)) / pixel_x + EPS)
    right = math.ceil(float(np.max(xs)) / pixel_x - EPS)
    bottom = math.floor(float(np.min(ys)) / pixel_y + EPS)
    top = math.ceil(float(np.max(ys)) / pixel_y - EPS)
    width, height = max(right - left, 1), max(top - bottom, 1)
    x0, y0 = _round(left * pixel_x, pixel_x), _round(top * pixel_y, pixel_y)
    return Grid(crs, x0, y0, pixel_x, pixel_y, width, height)


def _round(value: float, pixel: float) -> float:
    """A grid origin without float noise: a millionth of a pixel is far below anything a
    raster can show, and keeps 8543191.28 from printing as 8543191.280000001."""
    return round(value, max(0, -math.floor(math.log10(pixel))) + 6)


def _matrix(homography: Homography) -> Array:
    return np.array(homography.matrix, dtype=float)


def check_horizon(homography: Homography, size: tuple[int, int]) -> None:
    """The whole photo lies on the visible side of the homography (w > 0 at the corners,
    and so everywhere in the rectangle, w being linear)."""
    g, h, i = homography.matrix[2]
    width, height = size
    if min(i, g * width + i, h * height + i, g * width + h * height + i) <= TINY:
        raise OutputRefused("o horizonte da homografia cruza a foto")


def to_map(homography: Homography, x: Array, y: Array) -> tuple[Array, Array]:
    """Photo positions (corner origin) to map coordinates."""
    m = _matrix(homography)
    w = m[2, 0] * x + m[2, 1] * y + m[2, 2]
    return (m[0, 0] * x + m[0, 1] * y + m[0, 2]) / w, (m[1, 0] * x + m[1, 1] * y + m[1, 2]) / w


def to_photo(homography: Homography, east: Array, north: Array) -> tuple[Array, Array]:
    """Map coordinates to photo positions (corner origin); NaN where the inverse map is on
    or beyond its horizon, which is never inside the photo."""
    m = np.linalg.inv(_matrix(homography))
    w = m[2, 0] * east + m[2, 1] * north + m[2, 2]
    ok = w > TINY
    safe = np.where(ok, w, 1.0)
    x = np.where(ok, (m[0, 0] * east + m[0, 1] * north + m[0, 2]) / safe, np.nan)
    y = np.where(ok, (m[1, 0] * east + m[1, 1] * north + m[1, 2]) / safe, np.nan)
    return x, y


def boundary(size: tuple[int, int], samples: int) -> tuple[Array, Array]:
    """`samples` points per edge of the photo's outline, corners included."""
    width, height = size
    t = np.linspace(0.0, 1.0, samples)
    xs = np.concatenate([t * width, np.full(samples, width), (1 - t) * width, np.zeros(samples)])
    ys = np.concatenate([np.zeros(samples), t * height, np.full(samples, height), (1 - t) * height])
    return xs, ys


def source_positions(
    grid: Grid,
    homography: Homography,
    columns: Array,
    rows: Array,
    to_technical: Transform | None = None,
) -> tuple[Array, Array]:
    """Where, in the photo (corner origin), the centre of each output pixel comes from;
    `to_technical` takes a delivery grid's coordinates to the homography's map CRS."""
    x, y = grid.centres(columns, rows)
    if to_technical is not None:
        x, y = to_technical(x, y)
    return to_photo(homography, x, y)


def inside(x: Array, y: Array, size: tuple[int, int], margin: float = EDGE) -> NDArray[np.bool_]:
    """The validity of each output pixel: its centre falls on the photo or within `margin`
    photo pixels of its edge. With the default half pixel, the output pixel that holds a
    photo edge pixel is kept even when its centre lies just outside the photo, sampled
    from that edge: the photo's outermost pixels are never dropped."""
    width, height = size
    with np.errstate(invalid="ignore"):
        ok = (x >= -margin) & (x < width + margin) & (y >= -margin) & (y < height + margin)
        return np.asarray(ok)
