"""A synthetic sheet for the coarse localization (EPIC-022 Lote 2).

The reference is an 8 km textured landscape (EPSG:32723, 2 m). The target is a 1.5 km
piece of it seen through a known homography (rotation, a little perspective) at about
2.5 m, saved without georeferencing like a scanned photo; `truth_center` is where its
centre really is. A second target comes from another landscape: it lies nowhere.
"""

import warnings
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from numpy.typing import NDArray
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

ORIGIN, GSD, SIZE = (300000.0, 8400000.0), 2.0, 4000
TARGET = (600, 560)  # width, height in pixels


def landscape(size: int, seed: int) -> NDArray[np.uint8]:
    rng = np.random.default_rng(seed)
    image = np.zeros((size, size), np.float64)
    for sigma, weight in ((40, 1.0), (12, 0.6), (4, 0.35)):
        image += weight * cv2.GaussianBlur(rng.standard_normal((size, size)), (0, 0), sigma)
    for _ in range(1500):
        x, y = (int(v) for v in rng.integers(0, size, 2))
        axes = tuple(int(v) for v in rng.integers(6, 50, 2))
        cv2.ellipse(
            image, (x, y), axes, float(rng.uniform(0, 180)), 0, 360, float(rng.uniform(-2, 2)), -1
        )
    image = (image - image.min()) / (image.max() - image.min())
    return np.asarray(np.rint(image * 254 + 1), np.uint8)


def photo_to_reference() -> NDArray[np.float64]:
    """Target pixel centre -> reference pixel centre: about 2.5 m, rotated 20 degrees."""
    c, s = 1.25 * np.cos(np.radians(20)), 1.25 * np.sin(np.radians(20))
    return np.array([[c, -s, 2600.0], [s, c, 1100.0], [1e-5, -1e-5, 1.0]])


@dataclass(frozen=True)
class Sheet:
    reference: Path
    target: Path
    stranger: Path
    bounds: tuple[float, float, float, float]
    truth_center: tuple[float, float]

    def truth(self, corner_px: NDArray[np.float64]) -> NDArray[np.float64]:
        """Original target pixels (corner convention) -> map coordinates."""
        centre = corner_px - 0.5
        ref = (
            cv2.perspectiveTransform(centre.reshape(-1, 1, 2), photo_to_reference()).reshape(-1, 2)
            + 0.5
        )
        return np.column_stack((ORIGIN[0] + ref[:, 0] * GSD, ORIGIN[1] - ref[:, 1] * GSD))


def _photo(path: Path, world: NDArray[np.uint8]) -> None:
    photo = cv2.warpPerspective(
        world, photo_to_reference(), TARGET, flags=cv2.INTER_AREA | cv2.WARP_INVERSE_MAP
    )
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(
            path, "w", driver="GTiff", width=TARGET[0], height=TARGET[1], count=1, dtype="uint8"
        ) as out,
    ):
        out.write(photo, 1)


@pytest.fixture(scope="session")
def sheet(tmp_path_factory: pytest.TempPathFactory) -> Sheet:
    folder = tmp_path_factory.mktemp("folha-sintetica")
    world = landscape(SIZE, 22)
    reference = folder / "referencia.tif"
    with rasterio.open(
        reference,
        "w",
        driver="GTiff",
        width=SIZE,
        height=SIZE,
        count=1,
        dtype="uint8",
        crs="EPSG:32723",
        transform=from_origin(*ORIGIN, GSD, GSD),
        nodata=0,
    ) as out:
        out.write(world, 1)
    _photo(folder / "alvo.tif", world)
    _photo(folder / "estranho.tif", landscape(SIZE, 99))
    centre = np.array([[TARGET[0] / 2 - 0.5, TARGET[1] / 2 - 0.5]])
    px = cv2.perspectiveTransform(centre.reshape(-1, 1, 2), photo_to_reference()).reshape(2) + 0.5
    truth = (ORIGIN[0] + px[0] * GSD, ORIGIN[1] - px[1] * GSD)
    bounds = (ORIGIN[0], ORIGIN[1] - SIZE * GSD, ORIGIN[0] + SIZE * GSD, ORIGIN[1])
    return Sheet(reference, folder / "alvo.tif", folder / "estranho.tif", bounds, truth)
