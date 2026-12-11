"""What the SGV measures (EPIC-024 Lote 2): a candidate seen through its published
contract (homography-candidate 1.1.0), plus what the verifier needs from outside it.

The SGV is independent of the producer (ADR-046): it reads only the homography, the inlier
correspondences and counts the candidate declares, and adds the target's approximate GSD
(for the expected footprint), the reference CRS, and the context area (the prior, when
there is one) to check plausibility. Nothing here comes from the matcher's internals.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Evidence:
    candidate_id: str
    estimated: bool
    homography: NDArray[np.float64] | None  # 3x3, original target pixel -> map
    inliers: NDArray[np.float64]  # (n, 4): target x, y, easting, northing
    candidates: int  # putative correspondences before the robust estimator
    size: tuple[int, int]  # target width, height in pixels
    gsd_m: float  # approximate target GSD (scale and scan resolution)
    candidate_crs: str
    reference_crs: str
    window: Box  # the reference window the candidate was matched in
    context: Box | None  # the prior area in the reference CRS, when declared
    terrain: Box | None = None  # terrain bounding box of the photo's mask, original pixels
