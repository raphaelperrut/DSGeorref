"""The MatchSet of a target-reference pair (EPIC-023 Lote 2, DDD aggregate MatchSet).

Prepares both images, detects RootSIFT on each, matches them, and returns every surviving
correspondence twice: in working pixels (for the estimator, Lote 3) and in the contract
spaces, original target pixel and reference map coordinates (ADR-041), with the feature
and candidate counts the homography candidate reports.

An external matcher (an AI matcher of BC-009, EPIC-050) can take the place of RootSIFT:
it gets the same working images and masks and returns matched points; whatever it returns
outside the target's terrain or the reference's valid area is dropped here, whatever the
matcher did.
"""

from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain.homography import MatchingProfile
from ..raster.reading import ReferenceWindow, TargetImage, to_corner
from .features import detect
from .matching import match
from .preparation import equalise, reference_mask, target_mask

Points = NDArray[np.float64]


@dataclass(frozen=True)
class MatchSet:
    target_working: Points  # (n, 2) target working pixels, centre convention
    reference_working: Points  # (n, 2) reference working pixels, centre convention
    target_pixels: Points  # (n, 2) original target pixels, corner convention
    reference_map: Points  # (n, 2) easting, northing in the reference CRS
    target_features: int
    reference_features: int

    def __len__(self) -> int:
        return int(self.target_working.shape[0])


class ExternalMatcher(Protocol):
    """Matches two working images: (n, 2) target and reference points in working pixels,
    centre convention, row by row the same correspondence, and how many features each
    image had."""

    def match(
        self,
        target: NDArray[np.uint8],
        target_mask: NDArray[np.uint8],
        reference: NDArray[np.uint8],
        reference_mask: NDArray[np.uint8],
    ) -> tuple[Points, Points, int, int]: ...


def _inside(points: Points, mask: NDArray[np.uint8]) -> NDArray[np.bool_]:
    cols, rows = np.rint(points[:, 0]).astype(int), np.rint(points[:, 1]).astype(int)
    height, width = mask.shape
    inside = (cols >= 0) & (rows >= 0) & (cols < width) & (rows < height)
    keep = np.zeros(len(points), bool)
    keep[inside] = mask[rows[inside], cols[inside]] > 0
    return keep


def target_terrain(target: TargetImage, profile: MatchingProfile) -> NDArray[np.uint8]:
    """The analysis mask's terrain when there is one (EPIC-045); else the fixed band."""
    if target.terrain is None:
        return target_mask(target.valid, profile.preparation.target_border_ratio)
    return np.where(target.valid & target.terrain, 255, 0).astype(np.uint8)


def correspondences(
    target: TargetImage, reference: ReferenceWindow, profile: MatchingProfile, seed: int
) -> MatchSet:
    prep, det = profile.preparation, profile.detection
    a = detect(
        equalise(target.gray, target.valid, prep.clahe),
        target_terrain(target, profile),
        det.tile_px,
        det.tile_overlap_px,
        det.max_features_per_tile,
    )
    b = detect(
        equalise(reference.gray, reference.valid, prep.clahe),
        reference_mask(reference.valid, prep.reference_nodata_erode_px),
        det.tile_px,
        det.tile_overlap_px,
        det.max_features_per_tile,
    )
    found = match(a, b, target.gray.shape, profile.matching, seed)
    ta, rb = a.xy[found.target], b.xy[found.reference]
    return MatchSet(
        target_working=ta,
        reference_working=rb,
        target_pixels=target.to_original(to_corner(ta)),
        reference_map=reference.to_map(to_corner(rb)),
        target_features=len(a),
        reference_features=len(b),
    )


def _upright(shape: tuple[int, int], turn_deg: float) -> tuple[Points, tuple[int, int]]:
    """The affine (2 x 3, pixel centres) that turns an image clockwise by `turn_deg`, and the
    size (width, height) of the canvas that holds all of it."""
    height, width = shape
    a = np.radians(turn_deg)
    turn = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    corners = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], float)
    there = corners @ turn.T
    low = there.min(axis=0)
    size = np.ceil(np.round(there.max(axis=0) - low, 6)).astype(int) + 1
    return np.hstack([turn, -low[:, None]]), (int(size[0]), int(size[1]))


def external_correspondences(
    target: TargetImage,
    reference: ReferenceWindow,
    profile: MatchingProfile,
    matcher: ExternalMatcher,
    turn_deg: float = 0.0,
) -> MatchSet:
    """The MatchSet of an external matcher, kept only inside both masks. A photo known not to
    lie north up is shown to it turned by `turn_deg` (EPIC-101: the matchers only know photos
    near the reference's own orientation); its points come back to the photo as it is."""
    terrain = target_terrain(target, profile)
    valid = reference_mask(reference.valid, profile.preparation.reference_nodata_erode_px)
    seen, ground = target.gray, terrain
    if turn_deg:
        matrix, size = _upright(target.gray.shape, turn_deg)
        seen = np.asarray(cv2.warpAffine(seen, matrix, size, flags=cv2.INTER_LINEAR), np.uint8)
        ground = np.asarray(cv2.warpAffine(ground, matrix, size, flags=cv2.INTER_NEAREST), np.uint8)
    ta, rb, a, b = matcher.match(seen, ground, reference.gray, valid)
    ta, rb = np.asarray(ta, np.float64).reshape(-1, 2), np.asarray(rb, np.float64).reshape(-1, 2)
    if turn_deg:
        ta = (ta - matrix[:, 2]) @ matrix[:, :2]  # the inverse of a rotation is its transpose
    if len(ta) != len(rb):
        raise ValueError("o casador externo devolveu listas de pontos de tamanhos diferentes")
    keep = _inside(ta, terrain) & _inside(rb, valid)
    ta, rb = ta[keep], rb[keep]
    return MatchSet(
        target_working=ta,
        reference_working=rb,
        target_pixels=target.to_original(to_corner(ta)),
        reference_map=reference.to_map(to_corner(rb)),
        target_features=int(a),
        reference_features=int(b),
    )
