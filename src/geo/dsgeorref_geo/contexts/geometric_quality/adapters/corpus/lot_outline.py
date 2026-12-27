"""The outline of all the photos of a lot together, and the MI 1:100,000 sheets it touches
(EPIC-034, ADR-085): what the label of the box of photographs shows, and what a search for a
sheet looks at. For finding, not for measuring.
"""

import math
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject

VALID = "_georref_epsg_4674.validity.tif"
PIXEL_DEG, MOST = 0.0002, 4000  # some 22 m; wider lots have a larger pixel
LEAST = 0.0005  # of a lot: a sheet with less than this of it is only touched by the edge
SHEET_DEG = 0.5
Ring = list[tuple[float, float]]
Grid = Mapping[str, tuple[int, int]]  # by MI, west and south in half degrees


def _mask(paths: Sequence[Path]) -> tuple[Any, tuple[float, float, float]]:
    """Where there is a photo, and (west, north, pixel) of that."""
    boxes = []
    for path in paths:
        with rasterio.open(path) as src:
            boxes.append(tuple(src.bounds))
    west, south = (min(b[k] for b in boxes) for k in (0, 1))
    east, north = (max(b[k] for b in boxes) for k in (2, 3))
    pixel = max(PIXEL_DEG, (east - west) / MOST, (north - south) / MOST)
    west, north = west - 2 * pixel, north + 2 * pixel
    shape = tuple(math.ceil(side / pixel) + 2 for side in (north - south, east - west))
    found, where = np.zeros(shape, np.uint8), from_origin(west, north, pixel, pixel)
    for path in paths:
        one = np.zeros(shape, np.uint8)
        with rasterio.open(path) as src:
            reproject(rasterio.band(src, 1), one, dst_transform=where, dst_crs=src.crs,
                      resampling=Resampling.nearest)  # fmt: skip
        found |= (one > 0).astype(np.uint8)
    return found, (west, north, pixel)


def outline(
    final: Path, without: Collection[str] = ()
) -> tuple[list[Ring], tuple[Any, tuple[float, float, float]]]:
    """The rings of the photos together, a hole being a ring too, and the mask they came from."""
    there = sorted(final.glob(f"*{VALID}"))
    paths = [p for p in there if p.name.removesuffix(VALID) not in without]
    if not paths:
        raise ValueError(f"nenhuma foto georreferenciada em {final}")
    mask, (west, north, pixel) = _mask(paths)
    # the seams between photos are not holes of the lot
    whole = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    lines, _ = cv2.findContours(whole, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    rings = []
    for line in lines:
        if cv2.contourArea(line) < 200:
            continue
        near = cv2.approxPolyDP(line, 2, True)[:, 0]
        ring = [(round(west + (x + 0.5) * pixel, 5), round(north - (y + 0.5) * pixel, 5))
                for x, y in near.tolist()]  # fmt: skip
        if len(ring) >= 3:
            rings.append(ring)
    return rings, (mask, (west, north, pixel))


def sheets(seen: tuple[Any, tuple[float, float, float]], grid: Grid) -> list[tuple[str, float]]:
    """(MI, the part of the photos that lies on it), the one with the most first."""
    mask, (west, north, pixel) = seen
    rows, cols = np.nonzero(mask)
    x = np.floor((west + (cols + 0.5) * pixel) / SHEET_DEG).astype(int)
    y = np.floor((north - (rows + 0.5) * pixel) / SHEET_DEG).astype(int)
    places, times = np.unique(np.c_[x, y], axis=0, return_counts=True)
    named = {place: mi for mi, place in grid.items()}
    found = [(named[int(a), int(b)], n / len(rows)) for (a, b), n in
             zip(places.tolist(), times.tolist(), strict=True) if (a, b) in named]  # fmt: skip
    kept = [(mi, round(part, 4)) for mi, part in found if part >= LEAST]
    return sorted(kept, key=lambda each: (-each[1], each[0]))
