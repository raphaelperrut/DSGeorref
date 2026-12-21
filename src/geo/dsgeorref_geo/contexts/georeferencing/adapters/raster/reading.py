"""Read the target and a reference window at the working GSD (EPIC-023 Lote 2, ADR-041/043).

Both images come back as one band of 8 bits plus a validity mask, resampled by area
average straight from the file (the reference is never loaded whole), together with the
exact mapping of their working pixels:

- target: working pixel -> original target pixel, by the exact ratio of sizes;
- reference: working pixel -> map coordinates, by the window's affine transform.

Coordinates use the pixel-corner convention of the contracts (origin at the top-left
corner of the first pixel); OpenCV keypoints sit at pixel centres, so `to_corner` adds
half a pixel before any mapping. Grayscale comes from the visible bands only (ADR-044
preparation, without near infrared); a multiband file whose bands are not declared
red/green/blue is refused instead of guessed. Non 8-bit data is stretched linearly from
the minimum to the maximum valid value; CLAHE (preparation) does the local contrast.
"""

import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import ColorInterp, Resampling
from rasterio.errors import NotGeoreferencedWarning
from rasterio.windows import Window, from_bounds

from ...domain.homography import GeoreferencingError, MapFrame

Gray = NDArray[np.uint8]
Mask = NDArray[np.bool_]


class NoValidPixels(GeoreferencingError):
    """The area read holds no valid pixel (e.g. a window outside the reference)."""


LUMA = {ColorInterp.red: 0.299, ColorInterp.green: 0.587, ColorInterp.blue: 0.114}


@dataclass(frozen=True)
class TargetImage:
    gray: Gray
    valid: Mask
    width: int  # original size, pixels
    height: int
    terrain: Mask | None = None  # where features may be (analysis mask, EPIC-045)

    def to_original(self, corner_xy: NDArray[np.float64]) -> NDArray[np.float64]:
        """Working pixel (corner convention) -> original target pixel."""
        rows, cols = self.gray.shape
        scale = np.array([self.width / cols, self.height / rows], dtype=np.float64)
        return np.asarray(corner_xy * scale, dtype=np.float64)


@dataclass(frozen=True)
class ReferenceWindow:
    gray: Gray
    valid: Mask
    frame: MapFrame
    transform: tuple[float, float, float, float, float, float]  # a, b, c, d, e, f

    def to_map(self, corner_xy: NDArray[np.float64]) -> NDArray[np.float64]:
        """Working pixel (corner convention) -> (easting, northing) in `frame`."""
        a, b, c, d, e, f = self.transform
        x, y = corner_xy[:, 0], corner_xy[:, 1]
        return np.column_stack((a * x + b * y + c, d * x + e * y + f))


def to_corner(center_xy: NDArray[np.float64]) -> NDArray[np.float64]:
    """OpenCV pixel-centre coordinates -> pixel-corner coordinates."""
    return center_xy + 0.5


def _bands(src: rasterio.DatasetReader) -> list[tuple[int, float]]:
    if src.count == 1:
        return [(1, 1.0)]
    weights = [(i + 1, LUMA[c]) for i, c in enumerate(src.colorinterp) if c in LUMA]
    if len(weights) != 3:
        raise GeoreferencingError(
            "imagem multibanda sem bandas vermelho, verde e azul declaradas: "
            "não dá para formar o cinza só do visível"
        )
    return weights


def _gray(src: rasterio.DatasetReader, window: Window, shape: tuple[int, int]) -> tuple[Gray, Mask]:
    weights = _bands(src)
    out = (len(weights), *shape)
    data = src.read(
        [b for b, _ in weights],
        window=window,
        out_shape=out,
        resampling=Resampling.average,
        boundless=True,
        masked=True,
    )
    valid = ~np.ma.getmaskarray(data).any(axis=0)
    values = np.asarray(
        sum(w * data[i].filled(0).astype(np.float64) for i, (_, w) in enumerate(weights)),
        dtype=np.float64,
    )
    if not valid.any():
        raise NoValidPixels("nenhum pixel válido na área lida")
    if src.dtypes[0] != "uint8":
        low, high = float(values[valid].min()), float(values[valid].max())
        values = (values - low) * (255.0 / (high - low)) if high > low else values * 0
    gray = np.clip(np.rint(values), 0, 255).astype(np.uint8)
    gray[~valid] = 0
    return gray, valid


def _working_shape(width: float, height: float, scale: float) -> tuple[int, int]:
    rows, cols = round(height * scale), round(width * scale)
    if rows < 16 or cols < 16:
        raise GeoreferencingError("área de trabalho pequena demais para casar")
    return rows, cols


def read_target(path: Path, target_gsd_m: float, working_gsd_m: float) -> TargetImage:
    """The whole target at `working_gsd_m`, from its approximate GSD (scale and scan)."""
    if not target_gsd_m > 0:
        raise GeoreferencingError("GSD aproximado do alvo deve ser positivo")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)  # a historical photo
        with rasterio.open(path) as src:
            shape = _working_shape(src.width, src.height, target_gsd_m / working_gsd_m)
            gray, valid = _gray(src, Window(0, 0, src.width, src.height), shape)
            return TargetImage(gray, valid, src.width, src.height)


def reference_gsd(path: Path) -> float:
    """The native GSD of the reference, metres (the coarser axis)."""
    with rasterio.open(path) as src:
        return float(max(abs(src.res[0]), abs(src.res[1])))


def read_reference(
    path: Path, frame: MapFrame, bounds: tuple[float, float, float, float], working_gsd_m: float
) -> ReferenceWindow:
    """The reference inside `bounds` (its own CRS) at `working_gsd_m`; outside is invalid."""
    with rasterio.open(path) as src:
        if src.crs is None or src.crs.to_epsg() is None or f"EPSG:{src.crs.to_epsg()}" != frame.crs:
            raise GeoreferencingError(f"CRS da referência difere do declarado {frame.crs}")
        xmin, ymin, xmax, ymax = bounds
        window = from_bounds(xmin, ymin, xmax, ymax, transform=src.transform)
        shape = _working_shape(xmax - xmin, ymax - ymin, 1 / working_gsd_m)
        gray, valid = _gray(src, window, shape)
        t = src.window_transform(window)
        sx, sy = window.width / shape[1], window.height / shape[0]
        transform = (t.a * sx, t.b * sy, t.c, t.d * sx, t.e * sy, t.f)
        return ReferenceWindow(gray, valid, frame, transform)
