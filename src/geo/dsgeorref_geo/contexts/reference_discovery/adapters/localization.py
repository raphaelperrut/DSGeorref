"""Coarse localization of a target inside its prior area (EPIC-022 Lote 2).

The whole target, reduced to the coarse working GSD of the embedded BC-006 matching
profile, is matched against the reference read over the prior area (grown by half a
window, since a photo can spill over a sheet edge) with BC-006's own MatchSet, USAC_MAGSAC
and composition (`homography_of`). The localization is kept only when, all at once:
- the estimation succeeded with at least `min_inliers` inliers;
- the projected footprint's linear scale is within 1/r..r of the estimated footprint
  (`max_scale_ratio`), so a wild homography never places a photo;
- the projected centre lies inside the area read.
Its uncertainty is the estimator threshold in metres (threshold px x coarse GSD). It only
ranks windows: the final position always comes from the fine matching and the SGV.
"""

import math
from functools import lru_cache
from pathlib import Path

from dsgeorref_geo.contexts.georeferencing.adapters.pipeline import homography_of
from dsgeorref_geo.contexts.georeferencing.adapters.raster.reading import (
    NoValidPixels,
    ReferenceWindow,
    read_reference,
    read_target,
)
from dsgeorref_geo.contexts.georeferencing.domain.homography import (
    GeoreferencingError,
    Homography,
    MapFrame,
    MatchingProfile,
    derive_seed,
)

from ..domain.search import Localization, Reference, SearchProfile, Target
from ..domain.search.windows import Box


@lru_cache(maxsize=4)
def _reference(path: Path, crs: str, area: Box, gsd: float) -> ReferenceWindow:
    """The coarse reference over an area, read once per process (a sheet serves a lot)."""
    return read_reference(path, MapFrame(crs), area, gsd)


def _grown(box: Box, margin: float, limit: Box) -> Box | None:
    x0, y0 = max(box[0] - margin, limit[0]), max(box[1] - margin, limit[1])
    x1, y1 = min(box[2] + margin, limit[2]), min(box[3] + margin, limit[3])
    return (x0, y0, x1, y1) if x0 < x1 and y0 < y1 else None


def _scale(h: Homography, target: Target) -> float:
    w, hgt = target.size
    corners = [h.apply(x, y) for x, y in ((0, 0), (w, 0), (w, hgt), (0, hgt))]
    area = 0.5 * abs(
        sum(
            a[0] * b[1] - b[0] * a[1]
            for a, b in zip(corners, corners[1:] + corners[:1], strict=True)
        )
    )
    expected = target.footprint_m[0] * target.footprint_m[1]
    return math.sqrt(area / expected)


def locate(
    target: Target,
    target_path: Path,
    reference: Reference,
    reference_path: Path,
    area: Box,
    margin_m: float,
    profile: SearchProfile,
    matching: MatchingProfile,
) -> tuple[Localization | None, str]:
    """(localization, why): None with the reason when the coarse match is not kept."""
    gsd = matching.preparation.working_gsd_m
    read_area = _grown(area, margin_m, reference.bounds)
    if read_area is None:
        return None, "a área prévia não toca a referência de localização"
    seed = derive_seed(matching.seed_base, target.sha256, reference.sha256, matching.sha256)
    try:
        image = read_target(target_path, target.gsd_m, gsd)
        found = homography_of(
            image, _reference(reference_path, reference.crs, read_area, gsd), matching, seed
        )
    except NoValidPixels:
        return None, "sem pixels válidos da referência na área prévia"
    except GeoreferencingError as error:
        return None, f"casamento grosso impossível: {error}"
    inliers = found.counts[3]
    if found.homography is None or inliers < profile.min_inliers:
        code = found.failure[0] if found.failure else "poucos inliers"
        return None, f"casamento grosso sem evidência suficiente ({code}, {inliers} inliers)"
    h = found.homography
    scale = _scale(h, target)
    if not 1 / profile.max_scale_ratio <= scale <= profile.max_scale_ratio:
        return None, f"escala implausível do casamento grosso ({scale:.2f})"
    x, y = h.apply(target.size[0] / 2, target.size[1] / 2)
    if not (read_area[0] <= x <= read_area[2] and read_area[1] <= y <= read_area[3]):
        return None, "centro do casamento grosso fora da área prévia"
    uncertainty = matching.estimation.threshold_px * gsd
    return Localization(reference.asset_id, reference.crs, (x, y), uncertainty, inliers), "ok"
