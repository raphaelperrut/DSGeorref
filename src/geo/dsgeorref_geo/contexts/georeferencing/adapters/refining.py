"""Coarse-to-fine refinement of a candidate (EPIC-047 Lote 2, ADR-044, REQ-MAT-001).

The coarse level is the classical pipeline as it always was. Each finer level of the
profile's pyramid (`plan_levels`: down to the coarser of the two native GSDs) then:
1. reads the photo at that GSD (with its analysis mask, when there is one) and only the
   part of the reference window the current homography says the photo covers, plus a
   margin of twice the search radius;
2. detects RootSIFT on balanced tiles (`plan_tiles`), each keypoint kept by one tile;
3. matches guided by the current homography: each target feature only against the
   reference features within `search_radius_px` of where it should land (guided.py);
4. estimates the homography again, as at the coarse level.
A level replaces the current homography only if it improves it (decision D2 of the
Owner): an estimate, at least `min_inliers` inliers and no fewer than the level it would
replace (more evidence, not less), and an inlier residual of at most `max_rmse_px` of its
own pixels. (The inlier residual in metres is no measure of accuracy across levels: a
finer level admits more, harder points; so it is not compared.)
The first level that does not improve stops the refinement, and says why; the candidate
keeps the last level that did. The refinement never makes a candidate worse.

`rmse_px` of a level is the backward inlier residual (original target pixels) expressed
in that level's pixels.
"""

from dataclasses import replace

import numpy as np
from numpy.typing import NDArray

from ..domain.homography import GeoreferencingError, Homography, Level, MatchingProfile
from ..domain.pyramid import Pyramid, plan_levels, plan_tiles
from .masking.reading import read_terrain
from .pipeline import Outcome, PairInput, outcome_of
from .raster.reading import (
    NoValidPixels,
    ReferenceWindow,
    TargetImage,
    read_reference,
    read_target,
    reference_gsd,
    to_corner,
)
from .vision.correspondences import MatchSet, target_terrain
from .vision.features import Features, detect_tiles
from .vision.guided import guided_match
from .vision.preparation import equalise, reference_mask

Points = NDArray[np.float64]


def _footprint(
    h: Homography, target: TargetImage, window: tuple[float, ...], margin: float
) -> tuple[float, float, float, float]:
    """The reference bounds the photo covers under `h`, plus `margin`, within `window`."""
    corners = [(0.0, 0.0), (target.width, 0.0), (target.width, target.height), (0.0, target.height)]
    mapped = [h.apply(x, y) for x, y in corners]
    xs, ys = [p[0] for p in mapped], [p[1] for p in mapped]
    xmin, ymin = max(min(xs) - margin, window[0]), max(min(ys) - margin, window[1])
    xmax, ymax = min(max(xs) + margin, window[2]), min(max(ys) + margin, window[3])
    if xmin >= xmax or ymin >= ymax:
        raise NoValidPixels("a homografia atual leva a foto para fora da janela")
    return xmin, ymin, xmax, ymax


def _predicted(
    h: Homography, target: TargetImage, reference: ReferenceWindow, xy: Points
) -> tuple[Points, NDArray[np.bool_]]:
    """Where each target feature (level centre) should land, in reference level centre
    pixels, and which features land in front of the homography's horizon."""
    original = target.to_original(to_corner(xy))
    matrix = np.asarray(h.matrix, np.float64)
    w = original @ matrix[2, :2] + matrix[2, 2]
    ahead = w > 0
    safe = np.where(ahead, w, 1.0)
    east = (original @ matrix[0, :2] + matrix[0, 2]) / safe
    north = (original @ matrix[1, :2] + matrix[1, 2]) / safe
    a, b, c, d, e, f = reference.transform
    inverse = np.linalg.inv(np.array([[a, b], [d, e]]))
    pixels = np.column_stack((east - c, north - f)) @ inverse.T
    return pixels - 0.5, ahead


def _features(
    image: TargetImage | ReferenceWindow,
    mask: NDArray[np.uint8],
    profile: MatchingProfile,
    pyramid: Pyramid,
) -> Features:
    rows, cols = image.gray.shape
    tiles = plan_tiles(cols, rows, pyramid.tile_px, pyramid.tile_overlap_px)
    gray = equalise(image.gray, image.valid, profile.preparation.clahe)
    return detect_tiles(gray, mask, tiles, profile.detection.max_features_per_tile)


def _level(
    pair: PairInput, profile: MatchingProfile, seed: int, h: Homography, gsd: float
) -> Outcome:
    pyramid = profile.pyramid
    if pyramid is None:  # pragma: no cover - refine() is only called with a pyramid
        raise GeoreferencingError("perfil sem pirâmide")
    target = read_target(pair.target_path, pair.target_gsd_m, gsd)
    if pair.mask is not None:
        photo = (pair.target_sha256, target.width, target.height)
        target = replace(target, terrain=read_terrain(pair.mask, photo, target.gray.shape).working)
    margin = 2 * pyramid.search_radius_px * gsd
    reference = read_reference(
        pair.reference_path, pair.frame, _footprint(h, target, pair.window, margin), gsd
    )
    a = _features(target, target_terrain(target, profile), profile, pyramid)
    b = _features(
        reference,
        reference_mask(reference.valid, profile.preparation.reference_nodata_erode_px),
        profile,
        pyramid,
    )
    predicted, ahead = _predicted(h, target, reference, a.xy)
    keep = np.flatnonzero(ahead)
    a = Features(a.xy[keep], a.descriptors[keep])
    found = guided_match(a, b, predicted[keep], pyramid.search_radius_px, profile.matching.ratio)
    ta, rb = a.xy[found.target], b.xy[found.reference]
    matches = MatchSet(
        ta, rb, target.to_original(to_corner(ta)), reference.to_map(to_corner(rb)), len(a), len(b)
    )
    return outcome_of(matches, target, reference, profile, seed)


def _judge(
    found: Outcome, current: Outcome, gsd: float, pair: PairInput, pyramid: Pyramid
) -> tuple[str, float | None, str | None]:
    """Status, residual in level pixels and reason of a finer level."""
    if found.homography is None or found.residuals is None:
        code, detail = found.failure or ("estimation_failed", "sem homografia")
        return "failed", None, f"{code}: {detail}"
    rmse = round(found.residuals[0] * pair.target_gsd_m / gsd, 3)
    if found.counts[3] < pyramid.min_inliers:
        return "rejected", rmse, f"{found.counts[3]} inliers; o perfil exige {pyramid.min_inliers}"
    if rmse > pyramid.max_rmse_px:
        return "rejected", rmse, f"resíduo de {rmse} px; o perfil admite {pyramid.max_rmse_px}"
    if found.counts[3] < current.counts[3]:
        detail = f"{found.counts[3]} inliers, menos que os {current.counts[3]} do nível anterior"
        return "rejected", rmse, detail
    return "accepted", rmse, None


def refine(
    pair: PairInput, profile: MatchingProfile, seed: int, coarse: Outcome
) -> tuple[Outcome, tuple[Level, ...]]:
    """The best candidate of the pyramid and the history of its levels, coarse first."""
    pyramid = profile.pyramid
    gsds = plan_levels(
        profile.preparation.working_gsd_m,
        pyramid,
        (pair.target_gsd_m, reference_gsd(pair.reference_path)),
    )
    if coarse.homography is None or coarse.residuals is None:
        reason = ": ".join(coarse.failure or ("estimation_failed", "sem homografia"))
        return coarse, (Level(gsds[0], "failed", coarse.counts, None, reason),)
    first = round(coarse.residuals[0] * pair.target_gsd_m / gsds[0], 3)
    history, current = [Level(gsds[0], "accepted", coarse.counts, first, None)], coarse
    for gsd in gsds[1:]:
        if pyramid is None or current.homography is None:
            break
        try:
            found = _level(pair, profile, seed, current.homography, gsd)
        except NoValidPixels as error:
            found = Outcome(None, ("no_overlap", str(error)), (0, 0, 0, 0))
        status, rmse, why = _judge(found, current, gsd, pair, pyramid)
        history.append(Level(gsd, status, found.counts, rmse, why))
        if status != "accepted":
            break
        current = found
    return current, tuple(history)
