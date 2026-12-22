"""`dsgeorref ops reference-triage` (EPIC-098 Lote 3, ADR-073 D5): where a relative mosaic
probably falls in Brazil, sheet by sheet of the MI 1:100,000 grid.

MOSAIC (a mosaico-relativo.json or its folder) --gsd-m M (the mosaic's ground pixel, e.g.
2.54 for 1:60,000 scanned at 600 dpi) --coarse FILE (Landsat MSS mosaic of Brazil, EPSG:4674)
--fine FILE (Landsat TM mosaic) --profile FILE --out DIR [--component ID] [--sheets GPKG]
[--cache DIR] [--truth MI ...]. The national rasters are read in place, sheet by sheet (a
window each), never copied. Each sheet's features are cached (`--cache`, by default in
`--out`), so a second run, or a run interrupted, does not read the sheets again. Progress
goes to stderr. Writes `triagem.json` (reference-triage 1.0.0) and `triagem.gpkg` (layers
`candidatas`, the reported sheets with their position, and `pegadas`, where the mosaic would
fall in each). Exit 0 candidates found, 3 none, 1 unusable input.
"""

import math
import sqlite3
import struct
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.windows import from_bounds

from ..domain.triage import TriageError, TriageProfile

SHEETS = Path(__file__).resolve().parents[1] / "data" / "mi_100k_brasil.gpkg"
M_LAT, M_LON = 110_574.0, 111_320.0
SIRGAS = 4674
CLAHE = cv2.createCLAHE(2.0, (8, 8))
Sheet = dict[str, Any]


def read_sheets(path: Path) -> list[Sheet]:
    """The MI sheets of a GeoPackage: fid, inom, mi and the envelope of the geometry (the
    standard binary header, little or big endian)."""
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        table, column = db.execute(
            "SELECT table_name, column_name FROM gpkg_geometry_columns"
        ).fetchone()
        sql = f'SELECT fid, inom, mi, "{column}" FROM "{table}"'  # nosec B608
        rows = db.execute(sql).fetchall()
    sheets = []
    for fid, inom, mi, blob in rows:
        flags = blob[3]
        if (flags >> 1) & 0b111 == 0:
            raise TriageError(f"folha {mi} sem envelope na geometria")
        order = "<" if flags & 1 else ">"
        west, east, south, north = struct.unpack(order + "4d", blob[8:40])
        sheets.append(
            {
                "fid": int(fid),
                "inom": str(inom),
                "mi": str(mi),
                "bounds": (west, south, east, north),
            }
        )
    return sheets


def _features(
    image: NDArray[np.uint8], count: int
) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    valid = cv2.erode(((image > 0) * 255).astype(np.uint8), np.ones((7, 7), np.uint8))
    points, descriptors = cv2.SIFT.create(nfeatures=count).detectAndCompute(
        CLAHE.apply(image), valid
    )
    if descriptors is None or not points:
        return np.zeros((0, 2), np.float32), np.zeros((0, 128), np.float32)
    return np.asarray([p.pt for p in points], np.float32), np.asarray(descriptors, np.float32)


def query(
    raster: Path, gsd_m: float, target_m: float, count: int
) -> tuple[NDArray[np.float64], NDArray[np.float32], tuple[int, int]]:
    """The mosaic at `target_m` per pixel: its features (in metres) and its size (pixels)."""
    with rasterio.open(raster) as src:
        factor = target_m / gsd_m
        shape = (max(8, round(src.height / factor)), max(8, round(src.width / factor)))
        image = src.read(1, out_shape=shape, resampling=Resampling.average).astype(np.uint8)
    points, descriptors = _features(image, count)
    return points.astype(np.float64) * target_m, descriptors, (shape[1], shape[0])


def _sheet_features(src: Any, sheet: Sheet, target_m: float, count: int) -> dict[str, NDArray[Any]]:
    west, south, east, north = sheet["bounds"]
    lat = (south + north) / 2
    width = max(8, round((east - west) * M_LON * math.cos(math.radians(lat)) / target_m))
    height = max(8, round((north - south) * M_LAT / target_m))
    window = from_bounds(west, south, east, north, src.transform)
    image = src.read(
        1,
        window=window,
        out_shape=(height, width),
        boundless=True,
        fill_value=0,
        resampling=Resampling.average,
    ).astype(np.uint8)
    points, descriptors = _features(image, count)
    lon = west + (points[:, 0] + 0.5) / width * (east - west)
    lat_ = north - (points[:, 1] + 0.5) / height * (north - south)
    return {"lonlat": np.c_[lon, lat_].astype(np.float64), "desc": descriptors}


def _cached(
    cache: Path, src: Any, sheet: Sheet, target_m: float, count: int
) -> dict[str, NDArray[Any]]:
    path = cache / f"{sheet['fid']}.npz"
    if path.exists():
        with np.load(path) as stored:
            return {"lonlat": stored["lonlat"], "desc": stored["desc"]}
    found = _sheet_features(src, sheet, target_m, count)
    np.savez(path, lonlat=found["lonlat"], desc=found["desc"])
    return found


def _score(
    q: tuple[Any, Any],
    block: tuple[Any, Any],
    centre: tuple[float, float],
    profile: TriageProfile,
    target_m: float,
) -> dict[str, Any]:
    """Inliers of a similarity from the mosaic (metres) to the block (metres around the
    sheet's centre), with the scale within the tolerance; and where the mosaic falls."""
    (qpts, qdesc), (lonlat, desc) = q, block
    if len(desc) < 8 or len(qdesc) < 8:
        return {"inliers": 0}
    cx, cy = centre
    xy = np.c_[
        (lonlat[:, 0] - cx) * M_LON * math.cos(math.radians(cy)), -(lonlat[:, 1] - cy) * M_LAT
    ]
    matches = cv2.BFMatcher(cv2.NORM_L2).knnMatch(desc, qdesc, k=2)
    good = [m[0] for m in matches if len(m) == 2 and m[0].distance < profile.ratio * m[1].distance]
    if len(good) < profile.min_inliers:
        return {"inliers": 0}
    a = qpts[[g.trainIdx for g in good]]
    b = xy[[g.queryIdx for g in good]]
    return similarity(
        a, b, profile.ransac_px * target_m, profile.scale_tolerance_ratio, profile.min_inliers
    )


def similarity(
    a: NDArray[Any], b: NDArray[Any], threshold_m: float, tolerance: float, fewest: int
) -> dict[str, Any]:
    """The similarity that takes `a` to `b` (metres), with its inliers; none when its scale
    is off the tolerance or it has fewer than `fewest`."""
    found: tuple[Any, Any] = cv2.estimateAffinePartial2D(
        a, b, method=cv2.RANSAC, maxIters=4000, ransacReprojThreshold=threshold_m
    )
    matrix, inliers = found
    if matrix is None or inliers is None:
        return {"inliers": 0}
    scale = math.hypot(matrix[0, 0], matrix[1, 0])
    if abs(scale - 1) > tolerance or int(inliers.sum()) < fewest:
        return {"inliers": 0}
    return {
        "inliers": int(inliers.sum()),
        "scale": round(scale, 4),
        "rotation_deg": round(math.degrees(math.atan2(matrix[1, 0], matrix[0, 0])), 2),
        "matrix": matrix.tolist(),
    }


def footprint(
    result: Mapping[str, Any], centre: tuple[float, float], size_m: tuple[float, float]
) -> list[list[float]]:
    matrix = np.asarray(result["matrix"])
    width, height = size_m
    corners = np.array([[0, 0, 1], [width, 0, 1], [width, height, 1], [0, height, 1]], float)
    moved = corners @ matrix.T
    cx, cy = centre
    return [[cx + x / (M_LON * math.cos(math.radians(cy))), cy - y / M_LAT] for x, y in moved]
