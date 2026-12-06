"""A synthetic pair with known geometry (EPIC-023 Lote 2): no corpus image is needed.

The reference is a deterministic textured landscape written as a GeoTIFF (EPSG:32723,
2 m). The target is that landscape seen through a known homography (rotation, scale and
a little perspective), at about 2.5 m, saved without georeferencing like a scanned photo.
`truth` maps original target pixels (corner convention) to map coordinates.
"""

import json
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.georeferencing.domain.homography import MatchingProfile, parse_profile
from numpy.typing import NDArray
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
EXAMPLE = ROOT / (
    "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/"
    "examples/matching-profile.example.json"
)
ORIGIN = (200000.0, 8500000.0)  # top-left corner of the reference, metres
REF_GSD, REF_SIZE = 2.0, 1600
TARGET_SIZE = (1200, 1100)  # width, height


def landscape(size: int, seed: int) -> NDArray[np.uint8]:
    rng = np.random.default_rng(seed)
    image = np.zeros((size, size), np.float64)
    for sigma, weight in ((24, 1.0), (8, 0.6), (3, 0.35)):
        image += weight * cv2.GaussianBlur(rng.standard_normal((size, size)), (0, 0), sigma)
    for _ in range(400):
        x, y = rng.integers(0, size, 2)
        axes = tuple(int(v) for v in rng.integers(4, 30, 2))
        cv2.ellipse(
            image,
            (int(x), int(y)),
            axes,
            float(rng.uniform(0, 180)),
            0,
            360,
            float(rng.uniform(-2, 2)),
            -1,
        )
    image = (image - image.min()) / (image.max() - image.min())
    return np.asarray(np.rint(image * 255), np.uint8)


def target_to_reference_centre() -> NDArray[np.float64]:
    """Target pixel centre -> reference pixel centre: rotation, ~1.25 scale, perspective."""
    angle = np.radians(12.0)
    scale = 1.25
    c, s = scale * np.cos(angle), scale * np.sin(angle)
    return np.array([[c, -s, 260.0], [s, c, 120.0], [2e-5, -1.5e-5, 1.0]])


@dataclass(frozen=True)
class Pair:
    target: Path
    reference: Path
    bounds: tuple[float, float, float, float]
    truth: Callable[[NDArray[np.float64]], NDArray[np.float64]]


def _truth(points: NDArray[np.float64]) -> NDArray[np.float64]:
    shift = np.array([[1, 0, 0.5], [0, 1, 0.5], [0, 0, 1]])
    corner = shift @ target_to_reference_centre() @ np.linalg.inv(shift)
    ref = cv2.perspectiveTransform(points.reshape(-1, 1, 2), corner).reshape(-1, 2)
    return np.column_stack((ORIGIN[0] + ref[:, 0] * REF_GSD, ORIGIN[1] - ref[:, 1] * REF_GSD))


@pytest.fixture(scope="session")
def pair(tmp_path_factory: pytest.TempPathFactory) -> Pair:
    folder = tmp_path_factory.mktemp("par-sintetico")
    world = landscape(REF_SIZE, 1127)
    reference = folder / "referencia.tif"
    with rasterio.open(
        reference,
        "w",
        driver="GTiff",
        width=REF_SIZE,
        height=REF_SIZE,
        count=1,
        dtype="uint8",
        crs="EPSG:32723",
        transform=from_origin(*ORIGIN, REF_GSD, REF_GSD),
        nodata=0,
    ) as out:
        out.write(np.maximum(world, 1), 1)
    photo = cv2.warpPerspective(
        world,
        target_to_reference_centre(),
        TARGET_SIZE,
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
    )
    photo = np.asarray(np.clip(255 * (photo / 255.0) ** 0.8, 1, 255), np.uint8)  # film tone
    target = folder / "alvo.tif"
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(
            target,
            "w",
            driver="GTiff",
            width=TARGET_SIZE[0],
            height=TARGET_SIZE[1],
            count=1,
            dtype="uint8",
        ) as out,
    ):
        out.write(photo, 1)
    size = REF_SIZE * REF_GSD
    bounds = (ORIGIN[0], ORIGIN[1] - size, ORIGIN[0] + size, ORIGIN[1])
    return Pair(target, reference, bounds, _truth)


@pytest.fixture
def profile() -> MatchingProfile:
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    document["detection"]["tile_px"] = 512
    document["detection"]["tile_overlap_px"] = 32
    return parse_profile(document)
