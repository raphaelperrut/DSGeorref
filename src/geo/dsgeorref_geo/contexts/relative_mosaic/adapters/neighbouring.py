"""Comparing two delivered photos where they overlap (EPIC-112 Lote 3, ADR-074).

`Comparer(files, profile)` reads each GeoTIFF once, in grey, at the profile's resolution (the
overviews), without the area with no data nor the frame around the photo (its printed marks
are the same in every photo, and matched each other), and finds its SIFT features (CLAHE
first). Two products are in the same scale and orientation, so the features are
matched as they are (Lowe's ratio); USAC_MAGSAC, with a tolerance wide enough for the relief,
drops the wrong matches without assuming that the two agree. The distance between the ground
coordinates of the surviving points is the mismatch, in metres, in the first file's CRS.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
from affine import Affine
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.warp import transform, transform_bounds

from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.delivered_image import in_metres

from ..domain.neighbours import Delivered, Mismatch, NeighbourProfile
from ..domain.profile import MosaicError

Array = NDArray[np.float64]


@dataclass(frozen=True)
class Read:
    crs: str
    bounds: tuple[float, float, float, float]
    ground: Array  # n x 2, in the CRS
    descriptors: NDArray[Any]


def read_delivered(path: Path, profile: NeighbourProfile) -> Read:
    with in_metres(path) as source:
        if source.crs is None or not source.crs.is_projected:
            raise MosaicError(f"{path.name}: o CRS deve ser projetado, em metros")
        factor = max(1.0, profile.gsd_m / abs(source.transform.a))
        shape = (max(1, round(source.height / factor)), max(1, round(source.width / factor)))
        image = source.read(1, out_shape=shape, resampling=Resampling.average)
        valid = source.dataset_mask(out_shape=shape)
        scale = source.transform * Affine.scale(source.width / shape[1], source.height / shape[0])
        crs, box = source.crs.to_string(), tuple(source.bounds)
    if image.dtype != np.uint8:
        raise MosaicError(f"{path.name}: uma foto de 8 bits era esperada")
    margin = 2 * max(1, round(profile.frame_margin_ratio * min(shape))) + 1
    inside = cv2.erode(
        np.asarray(valid, np.uint8),
        np.ones((margin, margin), np.uint8),
        borderType=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    sift = cv2.SIFT.create(nfeatures=profile.features)
    points, found = sift.detectAndCompute(cv2.createCLAHE(2.0, (8, 8)).apply(image), inside)
    pixels = np.asarray([k.pt for k in points], np.float64).reshape(-1, 2) + 0.5
    x, y = scale * (pixels[:, 0], pixels[:, 1])
    vectors = cast(Any, found)
    empty = np.zeros((0, 128))
    return Read(crs, box, np.stack([x, y], axis=1), empty if vectors is None else vectors)


class Comparer:
    def __init__(self, files: Mapping[Delivered, Path], profile: NeighbourProfile) -> None:
        self.files, self.profile = files, profile
        self.read: dict[Delivered, Read] = {}
        self.known: dict[tuple[Delivered, Delivered], Mismatch | None] = {}

    def _read(self, item: Delivered) -> Read:
        if item not in self.read:
            self.read[item] = read_delivered(self.files[item], self.profile)
        return self.read[item]

    def _near(self, first: Read, second: Read) -> bool:
        west, south, east, north = first.bounds
        other = transform_bounds(second.crs, first.crs, *second.bounds)
        margin = self.profile.search_margin_m
        return bool(
            other[0] < east + margin
            and other[2] > west - margin
            and other[1] < north + margin
            and other[3] > south - margin
        )

    def _compare(self, first: Read, second: Read) -> Mismatch | None:
        profile = self.profile
        few = min(len(first.descriptors), len(second.descriptors)) < profile.min_points
        if few or not self._near(first, second):
            return None
        matches = cv2.BFMatcher(cv2.NORM_L2).knnMatch(first.descriptors, second.descriptors, k=2)
        good = [
            m[0] for m in matches if len(m) == 2 and m[0].distance < profile.ratio * m[1].distance
        ]
        if len(good) < profile.min_points:
            return None
        a = first.ground[[g.queryIdx for g in good]]
        b = second.ground[[g.trainIdx for g in good]]
        if first.crs != second.crs:
            b = np.stack(transform(second.crs, first.crs, b[:, 0], b[:, 1])[:2], axis=1)
        origin, limit = a.mean(axis=0), profile.ransac_px * profile.gsd_m
        _, kept = cv2.findHomography(
            a - origin, b - origin, cv2.USAC_MAGSAC, limit, maxIters=10_000, confidence=0.999
        )
        inside = np.zeros(len(a), bool) if kept is None else np.asarray(kept).ravel() > 0
        if int(inside.sum()) < profile.min_points:
            return None
        far = np.linalg.norm(a[inside] - b[inside], axis=1)
        return Mismatch(int(inside.sum()), float(np.median(far)), float(np.percentile(far, 95)))

    def __call__(self, first: Delivered, second: Delivered) -> Mismatch | None:
        a, b = sorted((first, second), key=lambda d: (d.photo_id, d.attempt))
        if (a, b) not in self.known:
            self.known[a, b] = self._compare(self._read(a), self._read(b))
        return self.known[a, b]
