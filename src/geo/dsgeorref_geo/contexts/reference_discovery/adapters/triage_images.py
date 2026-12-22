"""The images the AI matchers of the national triage see (EPIC-112 Lote 2, ADR-074 D4): the
relative mosaic, whole and in any turn, and each MI sheet with its margin."""

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.windows import from_bounds

from ..domain.triage.matchers import MatcherStep
from .triage import CLAHE, M_LAT, M_LON, Sheet
from .triage_command import centre_of

Image = tuple[NDArray[np.uint8], NDArray[np.uint8]]  # grey, mask


def prepared(image: NDArray[np.uint8]) -> Image:
    """Contrast stretched between percentiles 2 and 98, then CLAHE; the mask drops the
    border of what has image."""
    present = ((image > 0) * 255).astype(np.uint8)
    mask = cv2.erode(present, np.ones((5, 5), np.uint8)).astype(np.uint8)
    if not mask.any():
        return image, mask
    low, high = np.percentile(image[mask > 0], (2, 98))
    grey = np.clip((image.astype(np.float64) - low) / max(high - low, 1.0) * 254 + 1, 1, 255)
    return np.where(mask > 0, CLAHE.apply(grey.astype(np.uint8)), 0).astype(np.uint8), mask


def query_image(
    raster: Path, gsd_m: float, step: MatcherStep, longest: int, turned: bool
) -> tuple[Image, float]:
    """The mosaic at the step's pixel, or at the smallest one where it fits, in any turn when
    the step turns it; and that pixel."""
    with rasterio.open(raster) as src:
        side = math.hypot(src.height, src.width) if turned else max(src.height, src.width)
        pixel = max(step.gsd_m, side * gsd_m / (longest - 2 if turned else longest))
        shape = [min(longest, max(8, round(n * gsd_m / pixel))) for n in (src.height, src.width)]
        image = src.read(1, out_shape=tuple(shape), resampling=Resampling.average)
    return prepared(image.astype(np.uint8)), pixel


def turned_image(query: Image, degrees: float) -> tuple[Image, NDArray[np.float64]]:
    """The mosaic turned clockwise (y down, as the similarity's rotation) and the 2 x 3
    affine from its turned pixels back to the original ones."""
    if degrees == 0:
        return query, np.eye(2, 3)
    height, width = query[0].shape
    turn = cv2.getRotationMatrix2D(((width - 1) / 2, (height - 1) / 2), -degrees, 1.0)
    cos, sin = abs(turn[0, 0]), abs(turn[0, 1])
    size = (math.ceil(height * sin + width * cos), math.ceil(height * cos + width * sin))
    turn[:, 2] += [(size[0] - width) / 2, (size[1] - height) / 2]
    grey = cv2.warpAffine(query[0], turn, size)
    mask = cv2.warpAffine(query[1], turn, size, flags=cv2.INTER_NEAREST)
    back = np.asarray(cv2.invertAffineTransform(turn), np.float64)
    return (grey.astype(np.uint8), mask.astype(np.uint8)), back


def sheet_image(src: Any, sheet: Sheet, pixel: float, margin_km: float) -> Image:
    """The sheet and its margin, on a grid of metres around the sheet's centre."""
    lon, lat = centre_of(sheet)
    west, south, east, north = sheet["bounds"]
    metres = M_LON * math.cos(math.radians(lat))
    dx, dy = margin_km * 1000 / metres, margin_km * 1000 / M_LAT
    width = max(8, round((east - west + 2 * dx) * metres / pixel))
    height = max(8, round((north - south + 2 * dy) * M_LAT / pixel))
    half = (width * pixel / metres / 2, height * pixel / M_LAT / 2)
    window = from_bounds(lon - half[0], lat - half[1], lon + half[0], lat + half[1], src.transform)
    image = src.read(1, window=window, out_shape=(height, width), boundless=True, fill_value=0,
                     resampling=Resampling.average)  # fmt: skip
    return prepared(image.astype(np.uint8))
