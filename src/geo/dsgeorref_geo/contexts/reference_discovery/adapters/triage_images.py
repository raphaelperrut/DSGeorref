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

SPARE = 0.25  # of the longest side: what an image may lose at its ends
PIECE_STEP = 0.6  # of the longest side: neighbouring pieces share the rest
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


def query_image(raster: Path, gsd_m: float, step: MatcherStep) -> tuple[Image, float]:
    """The mosaic at the step's pixel, and that pixel. A mosaic too long for the matcher is
    cut (`pieces`), never made coarser: the analysis kept of Brazil is of one pixel."""
    pixel = step.gsd_m
    with rasterio.open(raster) as src:
        shape = [max(8, round(n * gsd_m / pixel)) for n in (src.height, src.width)]
        image = src.read(1, out_shape=tuple(shape), resampling=Resampling.average)
    return prepared(image.astype(np.uint8)), pixel


def pieces(image: Image, longest: int) -> list[tuple[Image, tuple[int, int]]]:
    """The image in overlapping pieces of up to `longest` px, each with where it starts
    (column, row); a piece with no image is left out. An image only a little too long loses
    its ends instead: a second piece would show almost the same and double the search."""
    step = max(1, round(longest * PIECE_STEP))

    def starts(size: int) -> list[int]:
        last = max(0, size - longest)
        if 0 < last <= longest * SPARE:
            return [last // 2]
        return [*range(0, last, step), last]

    found = []
    for top in starts(image[0].shape[0]):
        for left in starts(image[0].shape[1]):
            part = np.s_[top : top + longest, left : left + longest]
            if (image[1][part] > 0).any():
                found.append(((image[0][part], image[1][part]), (left, top)))
    return found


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


def sheet_image(
    src: Any, sheet: Sheet, pixel: float, margin_km: float, longest: int | None = None
) -> Image:
    """The sheet and its margin, on a grid of metres around the sheet's centre. With `longest`
    (px), the margin gives way: at the Equator, where the sheets are widest, by a pixel."""
    lon, lat = centre_of(sheet)
    west, south, east, north = sheet["bounds"]
    metres = M_LON * math.cos(math.radians(lat))
    dx, dy = margin_km * 1000 / metres, margin_km * 1000 / M_LAT
    width = max(8, round((east - west + 2 * dx) * metres / pixel))
    height = max(8, round((north - south + 2 * dy) * M_LAT / pixel))
    if longest is not None:
        width, height = min(width, longest), min(height, longest)
    half = (width * pixel / metres / 2, height * pixel / M_LAT / 2)
    window = from_bounds(lon - half[0], lat - half[1], lon + half[0], lat + half[1], src.transform)
    image = src.read(1, window=window, out_shape=(height, width), boundless=True, fill_value=0,
                     resampling=Resampling.average)  # fmt: skip
    return prepared(image.astype(np.uint8))
