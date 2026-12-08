"""The MatchSet of a target-reference pair (EPIC-023 Lote 2, DDD aggregate MatchSet).

Prepares both images, detects RootSIFT on each, matches them, and returns every surviving
correspondence twice: in working pixels (for the estimator, Lote 3) and in the contract
spaces, original target pixel and reference map coordinates (ADR-041), with the feature
and candidate counts the homography candidate reports.
"""

from dataclasses import dataclass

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
