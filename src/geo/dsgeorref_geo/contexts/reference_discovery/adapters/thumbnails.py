"""Visual similarity of two photos on thumbnails (EPIC-054 Lote 2, D2): each photo is read
once, reduced to `size` pixels on its long side, in grey, without the outer `margin` of
each side (the frame and its annotations look alike on every photo and would match
anywhere). ORB features, the ratio test and a RANSAC homography: the similarity is the
share of `full` inliers reached, from 0 to 1. A hint for grouping, never a georeference."""

import warnings
from pathlib import Path

import cv2
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning

MARGIN, RATIO, FULL, FEATURES = 0.12, 0.8, 40, 500


def read_grey(path: Path, size: int) -> np.ndarray:
    """The whole photo in grey, `size` pixels on its long side, stretched between its 1st
    and 99th percentiles."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)  # a photo: no map yet
        with rasterio.open(path) as src:
            scale = size / max(src.width, src.height)
            shape = (max(1, round(src.height * scale)), max(1, round(src.width * scale)))
            data = src.read(out_shape=(src.count, *shape), resampling=Resampling.average)
    grey = data.mean(axis=0) if data.shape[0] > 1 else data[0]
    low, high = np.percentile(grey, (1, 99))
    image = np.clip((grey - low) * 255.0 / max(float(high - low), 1e-6), 0, 255)
    result: np.ndarray = np.asarray(image, np.uint8)
    return result


class Thumbnails:
    def __init__(self, files: dict[str, Path], size: int) -> None:
        self.files, self.size = files, size
        self.cache: dict[str, tuple[object, np.ndarray | None]] = {}
        self.orb = cv2.ORB.create(nfeatures=FEATURES)

    def _grey(self, node: str) -> np.ndarray:
        grey = read_grey(self.files[node], self.size)
        height, width = grey.shape
        dy, dx = round(height * MARGIN), round(width * MARGIN)
        cropped: np.ndarray = np.ascontiguousarray(grey[dy : height - dy, dx : width - dx])
        return cropped

    def _features(self, node: str) -> tuple[object, np.ndarray | None]:
        if node not in self.cache:
            self.cache[node] = self.orb.detectAndCompute(self._grey(node), None)
        return self.cache[node]

    def similarity(self, a: str, b: str) -> float:
        (points_a, desc_a), (points_b, desc_b) = self._features(a), self._features(b)
        if desc_a is None or desc_b is None or len(desc_a) < 2 or len(desc_b) < 2:
            return 0.0
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(desc_a, desc_b, k=2)
        good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < RATIO * n.distance]
        if len(good) < 8:
            return 0.0
        src = np.array([points_a[m.queryIdx].pt for m in good], dtype=np.float32)  # type: ignore[index]
        dst = np.array([points_b[m.trainIdx].pt for m in good], dtype=np.float32)  # type: ignore[index]
        _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        inliers = 0 if mask is None else int(mask.sum())
        return min(1.0, inliers / FULL)
