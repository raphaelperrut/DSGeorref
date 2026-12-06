"""EPIC-023 Lote 1: smoke test of the native geo stack (ADR-043) the pipeline relies on.

It checks the capabilities, not versions: RootSIFT needs SIFT, ADR-045 needs USAC_MAGSAC,
ADR-044 needs FLANN and CLAHE; rasterio reads a GeoTIFF window with its CRS; pyproj keeps
easting-northing order (always_xy, ADR-041). Each also agrees with the domain homography.
"""

from pathlib import Path

import cv2
import numpy as np
import pyproj
import pytest
import rasterio
from dsgeorref_geo.contexts.georeferencing.domain import homography as h
from rasterio.transform import from_origin
from rasterio.windows import Window


def test_opencv_offers_what_adr_044_and_045_name() -> None:
    assert cv2.SIFT_create() is not None
    assert cv2.FlannBasedMatcher({"algorithm": 1, "trees": 8}, {"checks": 128}) is not None
    assert cv2.createCLAHE(2.0, (8, 8)) is not None
    assert isinstance(cv2.USAC_MAGSAC, int)


def test_opencv_and_the_domain_agree_on_applying_a_homography() -> None:
    rows = [[2.53, 0.08, 193412.6], [0.09, -2.52, 8541205.3], [1e-7, -3e-7, 1.0]]
    points = np.float64([[0, 0], [5400, 0], [5400, 5280], [0, 5280], [2700, 2640]])
    mapped = cv2.perspectiveTransform(points.reshape(-1, 1, 2), np.float64(rows)).reshape(-1, 2)
    domain = h.Homography.of(rows, h.MapFrame("EPSG:32723"))
    for (x, y), (e, n) in zip(points, mapped, strict=True):
        assert domain.apply(float(x), float(y)) == pytest.approx((e, n), abs=1e-6)


def test_rasterio_reads_a_window_with_its_crs_and_transform(tmp_path: Path) -> None:
    path = tmp_path / "ref.tif"
    data = np.arange(64 * 48, dtype=np.uint16).reshape(48, 64)
    profile = {
        "driver": "GTiff",
        "width": 64,
        "height": 48,
        "count": 1,
        "dtype": "uint16",
        "crs": "EPSG:32723",
        "transform": from_origin(200000.0, 8500000.0, 2.0, 2.0),
        "nodata": 0,
    }
    with rasterio.open(path, "w", **profile) as out:
        out.write(data, 1)
    with rasterio.open(path) as src:
        assert src.crs.to_epsg() == 32723
        window = Window(10, 5, 20, 8)
        assert np.array_equal(src.read(1, window=window), data[5:13, 10:30])
        assert src.window_transform(window) @ (0, 0) == (200020.0, 8499990.0)


def test_pyproj_keeps_easting_northing_order() -> None:
    to_utm = pyproj.Transformer.from_crs("EPSG:4674", "EPSG:32723", always_xy=True)
    easting, northing = to_utm.transform(-47.0, -15.5)
    assert 150_000 < easting < 850_000 and 8_000_000 < northing < 9_000_000
