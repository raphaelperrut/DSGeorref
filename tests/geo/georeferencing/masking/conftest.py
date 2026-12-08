"""A synthetic scanned aerial photo with what the analysis mask must see (EPIC-045): a
slightly rotated frame of near-black tones (1 to 3, never 0), a near-white film edge on
the left (252 to 254), fiducial crosses and a legend block on the frame, and terrain with
a dark shadow inside it. The truth of each pixel comes with it."""

import warnings
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from numpy.typing import NDArray
from rasterio.errors import NotGeoreferencedWarning

WIDTH, HEIGHT, FRAME, FILM = 2000, 1800, 90, 60
TERRAIN, EMPTY, METADATA = 0, 1, 2


@dataclass(frozen=True)
class Scan:
    path: Path
    truth: NDArray[np.uint8]  # class of each pixel
    shadow: tuple[slice, slice]  # a dark patch of terrain, away from the edge


def _terrain(rng: np.random.Generator) -> NDArray[np.uint8]:
    noise = rng.normal(0, 1, (HEIGHT // 8, WIDTH // 8))
    field = cv2.resize(noise, (WIDTH, HEIGHT), interpolation=cv2.INTER_CUBIC)
    field = cv2.GaussianBlur(field, (0, 0), 6) + rng.normal(0, 0.25, (HEIGHT, WIDTH))
    field = (field - field.min()) / (field.max() - field.min())
    return np.asarray(40 + field * 170, np.uint8)


def scan(folder: Path) -> Scan:
    rng = np.random.default_rng(45)
    image = _terrain(rng)
    shadow = (slice(800, 860), slice(900, 980))
    image[shadow] = rng.integers(4, 9, (60, 80))  # very dark, but inside the photo
    inner = np.zeros((HEIGHT, WIDTH), np.uint8)
    inner[FRAME : HEIGHT - FRAME, FRAME + FILM : WIDTH - FRAME] = 255
    rotation = cv2.getRotationMatrix2D((WIDTH / 2, HEIGHT / 2), 1.5, 1.0)
    inner = cv2.warpAffine(inner, rotation, (WIDTH, HEIGHT), flags=cv2.INTER_NEAREST)
    frame = rng.integers(1, 4, (HEIGHT, WIDTH)).astype(np.uint8)  # near black, not 0
    frame[:, :FILM] = rng.integers(252, 255, (HEIGHT, FILM))  # near-white film edge
    truth = np.where(inner > 0, TERRAIN, EMPTY).astype(np.uint8)
    photo = np.where(inner > 0, image, frame).astype(np.uint8)
    for x, y in ((150, 40), (WIDTH - 60, 40), (150, HEIGHT - 45), (WIDTH - 60, HEIGHT - 45)):
        cv2.line(photo, (x - 18, y), (x + 18, y), 230, 4)  # fiducial crosses
        cv2.line(photo, (x, y - 18), (x, y + 18), 230, 4)
        cv2.line(truth, (x - 18, y), (x + 18, y), METADATA, 4)
        cv2.line(truth, (x, y - 18), (x, y + 18), METADATA, 4)
    legend = (slice(HEIGHT - 70, HEIGHT - 30), slice(900, 1200))
    photo[legend] = np.where(rng.random((40, 300)) > 0.5, 210, 2)  # text-like block
    truth[legend] = np.where(photo[legend] > 100, METADATA, EMPTY)
    path = folder / "foto.tif"
    options = {"driver": "GTiff", "width": WIDTH, "height": HEIGHT, "count": 1, "dtype": "uint8"}
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path, "w", **options) as dst,
    ):
        dst.write(photo, 1)
    return Scan(path, truth, shadow)


@pytest.fixture(scope="module")
def scanned(tmp_path_factory: pytest.TempPathFactory) -> Scan:
    return scan(tmp_path_factory.mktemp("varredura"))
