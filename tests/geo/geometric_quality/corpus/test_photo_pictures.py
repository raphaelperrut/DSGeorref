"""The small picture of a delivered photo, for the map of the screens (EPIC-034, ADR-085)."""

import os
from pathlib import Path

import cv2
import numpy as np
import rasterio
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.photo_pictures import Pictures
from rasterio.transform import from_origin


def _photo(path: Path, value: int) -> Path:
    pixels, mask = np.full((1, 1200, 1800), value, np.uint8), np.zeros((1200, 1800), np.uint8)
    mask[:, :900] = 255
    with (
        rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True),
        rasterio.open(path, "w", driver="GTiff", width=1800, height=1200, count=1, dtype="uint8",
                      crs="EPSG:4674", transform=from_origin(-49, -17, 2e-5, 2e-5)) as out,
    ):  # fmt: skip
        out.write(pixels)
        out.write_mask(mask)
    return path


def test_the_picture_is_small_clear_outside_of_the_photo_and_made_once(tmp_path: Path) -> None:
    photo, out = _photo(tmp_path / "a.tif", 120), tmp_path / "mapa/fotos/a.webp"
    pictures = Pictures()
    assert pictures(photo, out) == out
    image = cv2.imread(str(out), cv2.IMREAD_UNCHANGED)
    assert image.shape == (600, 900, 4)
    assert (image[:, 5:440, 3] == 255).all() and (image[:, 460:, 3] == 0).all()
    assert abs(int(image[300, 200, 0]) - 120) <= 2
    first = out.stat().st_mtime_ns
    assert pictures(photo, out) == out and out.stat().st_mtime_ns == first
    _photo(photo, 30)  # the photo was made again
    os.utime(photo, ns=(first + 10**9, first + 10**9))
    pictures(photo, out)
    assert cv2.imread(str(out), cv2.IMREAD_UNCHANGED)[300, 200, 0] < 40
    assert sorted(p.name for p in out.parent.iterdir()) == ["a.webp"]


def test_a_photo_that_cannot_be_read_has_no_picture(tmp_path: Path) -> None:
    (tmp_path / "b.tif").write_bytes(b"tif")
    assert Pictures()(tmp_path / "b.tif", tmp_path / "b.webp") is None
    assert Pictures()(tmp_path / "c.tif", tmp_path / "c.webp") is None
    assert not (tmp_path / "b.webp").exists()
