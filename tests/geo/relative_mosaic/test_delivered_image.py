"""After a lot ends only the EPSG:4674 image of each photo stays, and comparing the photos reads it
as well as the one in metres (EPIC-113 Lote 6, ADR-084)."""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.delivered_image import (
    delivered_file,
    in_metres,
)
from dsgeorref_geo.contexts.relative_mosaic.adapters.neighbouring import Comparer
from dsgeorref_geo.contexts.relative_mosaic.domain.neighbours import (
    Delivered,
    parse_neighbour_profile,
)
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import calculate_default_transform, reproject

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())


@pytest.fixture
def final(tmp_path: Path) -> Path:
    """A photo delivered in both, with nothing outside of it."""
    rng = np.random.default_rng(3)
    ground = cv2.resize(rng.integers(30, 226, (120, 160), np.uint8), (1600, 1200),
                        interpolation=cv2.INTER_CUBIC)  # fmt: skip
    here = from_origin(700_000, 8_080_000, 5.0, 5.0)
    metres = tmp_path / "foto_georref_epsg_31982.tif"
    form = {"driver": "GTiff", "count": 1, "dtype": "uint8"}
    with rasterio.open(metres, "w", crs="EPSG:31982", transform=here, width=1600, height=1200,
                       **form) as out:  # fmt: skip
        out.write(ground, 1)
        out.write_mask(np.full((1200, 1600), 255, np.uint8))
        there, width, height = calculate_default_transform(
            out.crs, "EPSG:4674", 1600, 1200, *out.bounds
        )
    made = {"src_transform": here, "src_crs": "EPSG:31982", "dst_transform": there,
            "dst_crs": "EPSG:4674", "resampling": Resampling.bilinear}  # fmt: skip
    image, mask = np.zeros((height, width), np.uint8), np.zeros((height, width), np.uint8)
    reproject(ground, image, **made)
    reproject(np.full_like(ground, 255), mask, **made)
    with rasterio.open(tmp_path / "foto_georref_epsg_4674.tif", "w", crs="EPSG:4674",
                       transform=there, width=width, height=height, **form) as out:  # fmt: skip
        out.write(image, 1)
        out.write_mask(mask)
    (tmp_path / "foto_georref_epsg_4674.validity.tif").write_bytes(b"x")
    return tmp_path


def test_both_images_of_a_photo_are_in_the_same_place(final: Path) -> None:
    metres = delivered_file(final, "foto")
    assert metres is not None and metres.name.endswith("_31982.tif")
    kept = final / "guardada.tif"
    metres.rename(kept)
    only = delivered_file(final, "foto")
    assert only is not None and only.name == "foto_georref_epsg_4674.tif"
    with in_metres(kept) as first, in_metres(only) as second:
        assert first.crs == second.crs and second.crs.to_epsg() == 31982
        assert tuple(second.bounds) == pytest.approx(tuple(first.bounds), abs=400)
    profile = parse_neighbour_profile(
        json.loads((ROOT / "infra/mosaic-profiles/vizinhas-0.1.0.json").read_text("utf-8"))
    )
    a, b = (Delivered(n, "t", "s", n, "accepted", 0) for n in "ab")
    found = Comparer({a: kept, b: only}, profile)(a, b)
    assert found is not None and found.points > 100 and found.median_m < 1.0
    assert delivered_file(final, "outra") is None
