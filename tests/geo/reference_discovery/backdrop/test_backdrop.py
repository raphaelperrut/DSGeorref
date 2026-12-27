"""The image behind the photos of a lot, from what the lot already has (EPIC-032, ADR-083)."""

import json
from pathlib import Path

import numpy as np
import rasterio
from dsgeorref_geo.contexts.reference_discovery.adapters.backdrop import EMPTY, backdrop_file
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

BOUNDS = (-55.0, -20.5, -54.5, -20.0)


def _raster(path: Path, crs: str, west: float, north: float, pixel: float, values: np.ndarray):
    with rasterio.open(path, "w", driver="GTiff", width=values.shape[1], height=values.shape[0],
                       count=1, dtype=values.dtype, crs=crs, nodata=0,
                       transform=from_origin(west, north, pixel, pixel)) as made:  # fmt: skip
        made.write(values, 1)
    return path


def _draw(out: Path, *rasters: Path, bounds=BOUNDS, longest=500):
    return backdrop_file({"bounds": bounds, "raster": [str(r) for r in rasters], "out": str(out),
                          "longest_px": longest})  # fmt: skip


def test_the_image_falls_in_its_place_and_the_gaps_are_plain(tmp_path):
    # a ground that gets brighter to the east; the raster only reaches the middle of the area
    ramp = np.tile(np.linspace(20, 220, 300, dtype=np.uint8), (600, 1))
    land = _raster(tmp_path / "mss.tif", "EPSG:4674", -55.05, -19.95, 0.001, ramp)
    report, code = _draw(tmp_path / "mapa/landsat.jpg", land)
    assert code == 0 and report["extent"] == json.loads(
        (tmp_path / "mapa/landsat.json").read_text("utf-8")
    )["extent"]  # fmt: skip
    web = transform_bounds("EPSG:4326", "EPSG:3857", *BOUNDS)
    assert np.allclose(report["extent"], web, atol=0.01)
    assert max(report["width"], report["height"]) <= 500
    with rasterio.open(tmp_path / "mapa/landsat.jpg") as src:
        seen = src.read(1).astype(int)
    row = seen[seen.shape[0] // 2]
    fourth = len(row) // 4
    assert row[4] < row[fourth] < row[2 * fourth - 8]  # it follows the ground
    assert abs(int(row[3 * fourth]) - EMPTY) < 6  # nothing there
    assert sorted(p.name for p in (tmp_path / "mapa").iterdir()) == ["landsat.jpg", "landsat.json"]


def test_scenes_of_many_bits_and_two_zones_become_one_image_and_the_first_stays(tmp_path):
    west, south, east, north = transform_bounds("EPSG:4326", "EPSG:32721", *BOUNDS)
    half = int((east - west) / 2 / 100)
    tall = int((north - south) / 100) + 20
    noise = np.random.default_rng(1).integers(300, 900, (tall, half + 40), dtype=np.int16)
    left = _raster(tmp_path / "a.tif", "EPSG:32721", west - 1000, north + 1000, 100, noise)
    box = transform_bounds("EPSG:4326", "EPSG:32722", *BOUNDS)
    wide = np.full((tall + 40, int((box[2] - box[0]) / 100) + 40), 2000, np.int16)
    whole = _raster(tmp_path / "b.tif", "EPSG:32722", box[0] - 1000, box[3] + 1000, 100, wide)
    report, code = _draw(tmp_path / "cbers.jpg", left, whole)
    assert code == 0, report
    with rasterio.open(tmp_path / "cbers.jpg") as src:
        seen = src.read(1)
    assert seen[:, : seen.shape[1] // 3].std() > 10 and seen[:, -seen.shape[1] // 3 :].std() < 5


def test_it_is_never_finer_than_the_raster_and_says_when_there_is_nothing(tmp_path):
    flat = np.arange(1, 101, dtype=np.uint8).reshape(10, 10)
    coarse = _raster(tmp_path / "c.tif", "EPSG:4674", -55.0, -20.0, 0.05, flat)
    assert _draw(tmp_path / "c.jpg", coarse)[0]["width"] == 10
    far = _draw(tmp_path / "d.jpg", coarse, bounds=(-40, -10, -39, -9))
    assert far[1] == 3 and not (tmp_path / "d.jpg").exists()
    for wrong in ({"bounds": (1, 2, 0, 3)}, {"longest": 1}):
        assert _draw(tmp_path / "e.jpg", coarse, **wrong)[1] == 1
    assert _draw(tmp_path / "e.jpg", tmp_path / "nada.tif")[1] == 1
