"""One target-reference pair, files in, homography candidate out (EPIC-023 Lote 3).

Reads both images at the working GSD, finds the MatchSet, estimates the homography in
working pixels and composes it into the contract spaces (ADR-041):

    original target pixel --D--> working corner --(-1/2)--> working centre
      --H--> reference working centre --(+1/2)--> reference working corner --A--> map

With an analysis mask (EPIC-045 Lote 2), the target's features come only from its terrain;
a mask that is not this photo's raises, as an unreadable input does.

With an external matcher (an AI matcher of BC-009, EPIC-050 Lote 2), its correspondences
take the place of RootSIFT's at the working level, the candidate names the matcher (schema
1.3.0) and the rest is the same: estimation, pyramid and, later, the SGV. Since EPIC-051
every candidate is 1.4.0 and also names the estimator that made it (estimator.py).

Inside `sharing.shared_matches()` (EPIC-051 Lote 3), the MatchSet of a pair is found once
and reused by profiles that differ only in the estimation.

With a pyramid in the profile (EPIC-047), the coarse candidate is then refined level by
level (refining.py); the candidate keeps the finest level that improved it and the
history of every level.

Residuals are reported in both spaces (ADR-045): metres in the reference (forward) and
original pixels in the target (backward). Every failure becomes a coded candidate, never
an exception or a fallback; inputs that are not even readable still raise.
"""

import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np
import pyproj
import rasterio
from numpy.typing import NDArray

from ..domain.gcps import GcpSelection, select_gcps
from ..domain.homography import (
    GeoreferencingError,
    Homography,
    HomographyCandidate,
    Inlier,
    MapFrame,
    MatcherUse,
    MatchingProfile,
    WindowOrigin,
    derive_seed,
    estimator_use,
)
from .masking.reading import read_terrain
from .raster.reading import (
    NoValidPixels,
    ReferenceWindow,
    TargetImage,
    read_reference,
    read_target,
)
from .sharing import reuse
from .vision.correspondences import (
    ExternalMatcher,
    MatchSet,
    correspondences,
    external_correspondences,
)
from .vision.estimation import estimate

Matrix = NDArray[np.float64]


@dataclass(frozen=True)
class PairInput:
    candidate_id: str
    target_path: Path
    target_sha256: str
    target_gsd_m: float  # approximate, from scale and scan resolution
    reference_path: Path
    reference_sha256: str
    frame: MapFrame
    window: tuple[float, float, float, float]  # xmin, ymin, xmax, ymax in `frame`
    window_origin: WindowOrigin = field(default_factory=WindowOrigin)
    mask: Path | None = None  # folder of the target's analysis mask (EPIC-045 Lote 2)
    turn_deg: float = 0.0  # clockwise, to lie north up: what an external matcher sees (EPIC-101)


def libraries() -> dict[str, str]:
    return {
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "rasterio": rasterio.__version__,
        "gdal": rasterio.__gdal_version__,
        "pyproj": pyproj.__version__,
        "proj": pyproj.proj_version_str,
    }


def program() -> dict[str, str]:
    """The revision of DSGeorref that runs, when the scripts of a lot say it (EPIC-049). It goes to
    the record of who ran, never to a candidate: the same images give the same candidate."""
    revision = os.environ.get("DSGEOREF_REVISION", "")
    return {"dsgeorref": revision} if re.fullmatch(r"[0-9a-f]{40}", revision) else {}


@dataclass(frozen=True)
class Outcome:
    homography: Homography | None
    failure: tuple[str, str] | None
    counts: tuple[int, int, int, int]
    residuals: tuple[float, float] | None = None
    inliers: tuple[Inlier, ...] | None = None
    # every correspondence the estimator looked at and which it kept (EPIC-052)
    putatives: tuple[Inlier, ...] | None = None
    kept: tuple[bool, ...] | None = None


def to_contract_spaces(found: Matrix, target: TargetImage, reference: ReferenceWindow) -> Matrix:
    """Working-pixel homography -> original target pixel to reference map."""
    rows, cols = target.gray.shape
    down = np.diag([cols / target.width, rows / target.height, 1.0])
    half = np.array([[1.0, 0.0, 0.5], [0.0, 1.0, 0.5], [0.0, 0.0, 1.0]])
    a, b, c, d, e, f = reference.transform
    to_map = np.array([[a, b, c], [d, e, f], [0.0, 0.0, 1.0]])
    return np.asarray(to_map @ half @ found @ np.linalg.inv(half) @ down, np.float64)


def _apply(matrix: Matrix, points: NDArray[np.float64]) -> tuple[NDArray[np.float64], bool]:
    w = points @ matrix[2, :2] + matrix[2, 2]
    mapped = cv2.perspectiveTransform(points.reshape(-1, 1, 2), matrix).reshape(-1, 2)
    return np.asarray(mapped, np.float64), bool((w > 0).all())


def _rms(difference: NDArray[np.float64]) -> float:
    return round(float(np.sqrt(np.mean(np.sum(np.square(difference), axis=1)))), 3)


def _residuals(
    h: Homography, found: MatchSet, inliers: NDArray[np.bool_]
) -> tuple[float, float] | None:
    """Inlier RMSE: backward in original target pixels, forward in reference metres."""
    matrix = np.asarray(h.matrix, np.float64)
    src, dst = found.target_pixels[inliers], found.reference_map[inliers]
    forward, ahead = _apply(matrix, src)
    back, _ = _apply(np.linalg.inv(matrix), dst)
    return (_rms(back - src), _rms(forward - dst)) if ahead else None


def outcome_of(
    found: MatchSet,
    target: TargetImage,
    reference: ReferenceWindow,
    profile: MatchingProfile,
    seed: int,
) -> Outcome:
    """Estimation and composition of a MatchSet already found (one pyramid level)."""
    a, b, n = found.target_features, found.reference_features, len(found)
    minimum = profile.estimation.min_correspondences
    if min(a, b) < minimum:
        detail = f"{a} features no alvo e {b} na referência; o perfil exige {minimum}"
        return Outcome(None, ("too_few_features", detail), (a, b, n, 0))
    result = estimate(found.target_working, found.reference_working, profile.estimation, seed)
    counts = (a, b, n, int(result.inliers.sum()))
    if result.matrix is None:
        return Outcome(None, result.failure, counts)
    try:
        h = Homography.of(
            to_contract_spaces(result.matrix, target, reference).tolist(), reference.frame
        )
    except GeoreferencingError as error:
        return Outcome(None, ("non_invertible", str(error)), counts)
    residuals = _residuals(h, found, result.inliers)
    if residuals is None:
        detail = "inliers além do horizonte da homografia"
        return Outcome(None, ("degenerate_configuration", detail), counts)
    kept = zip(
        found.target_pixels[result.inliers], found.reference_map[result.inliers], strict=True
    )
    points = tuple((float(t[0]), float(t[1]), float(r[0]), float(r[1])) for t, r in kept)
    every = zip(found.target_pixels, found.reference_map, strict=True)
    putatives = tuple((float(t[0]), float(t[1]), float(r[0]), float(r[1])) for t, r in every)
    mask = tuple(bool(v) for v in result.inliers)
    return Outcome(h, None, counts, residuals, points, putatives, mask)


def homography_of(
    target: TargetImage, reference: ReferenceWindow, profile: MatchingProfile, seed: int
) -> Outcome:
    """MatchSet, estimation and composition for images already read (published: BC-005
    uses it for the coarse localization, at a coarse working GSD)."""
    return outcome_of(
        correspondences(target, reference, profile, seed), target, reference, profile, seed
    )


def georeference_pair(
    pair: PairInput,
    profile: MatchingProfile,
    external: tuple[ExternalMatcher, MatcherUse] | None = None,
) -> HomographyCandidate:
    """The candidate of `pair`; unreadable inputs raise, everything else is coded. With
    `external`, that matcher finds the correspondences and the candidate names it."""
    return georeference_with_gcps(pair, profile, external)[0]


def georeference_with_gcps(
    pair: PairInput,
    profile: MatchingProfile,
    external: tuple[ExternalMatcher, MatcherUse] | None = None,
) -> tuple[HomographyCandidate, GcpSelection | None]:
    """The candidate and, when the profile has `gcp_selection` (EPIC-052) and the pair was
    estimated, its final GCPs among every correspondence the estimator looked at. The
    selection never changes the homography (decision D1 of the Owner)."""
    candidate, outcome = _georeference(pair, profile, external)
    settings, h = profile.gcp_selection, outcome.homography
    if settings is None or h is None or outcome.putatives is None or outcome.kept is None:
        return candidate, None
    target = [p[:2] for p in outcome.putatives]
    reference = [p[2:] for p in outcome.putatives]
    size = candidate.target_size
    return candidate, select_gcps(target, reference, outcome.kept, h.matrix, size, settings)


def _georeference(
    pair: PairInput,
    profile: MatchingProfile,
    external: tuple[ExternalMatcher, MatcherUse] | None,
) -> tuple[HomographyCandidate, Outcome]:
    seed = derive_seed(profile.seed_base, pair.target_sha256, pair.reference_sha256, profile.sha256)
    gsd = profile.preparation.working_gsd_m
    target = read_target(pair.target_path, pair.target_gsd_m, gsd)
    if pair.mask is not None:
        photo = (pair.target_sha256, target.width, target.height)
        terrain = read_terrain(pair.mask, photo, target.gray.shape)
        target = replace(target, terrain=terrain.working)
    try:
        reference = read_reference(pair.reference_path, pair.frame, pair.window, gsd)
        inputs = (pair.target_sha256, pair.reference_sha256, pair.window, str(pair.mask))
        matching = (profile.preparation, profile.detection, profile.matching, profile.seed_base)
        key = (*inputs, *matching)
        if external is None:
            found = reuse(key, lambda: correspondences(target, reference, profile, seed))
        else:
            runner, use = external
            found = reuse(
                (*key, use, pair.turn_deg),
                lambda: external_correspondences(target, reference, profile, runner, pair.turn_deg),
            )
        outcome = outcome_of(found, target, reference, profile, seed)
    except NoValidPixels as error:
        outcome = Outcome(None, ("no_overlap", str(error)), (0, 0, 0, 0))
    levels = None
    if profile.pyramid is not None:  # EPIC-047: refine coarse to fine (refining.py)
        from .refining import refine

        outcome, levels = refine(pair, profile, seed, outcome)
    candidate = HomographyCandidate(
        candidate_id=pair.candidate_id,
        target_sha256=pair.target_sha256,
        target_size=(target.width, target.height),
        reference_sha256=pair.reference_sha256,
        frame=pair.frame,
        window=pair.window,
        profile=(profile.profile_id, profile.profile_version, profile.sha256),
        homography=outcome.homography,
        failure=outcome.failure,
        counts=outcome.counts,
        residuals=outcome.residuals,
        seed=seed,
        libraries=libraries(),
        inliers=outcome.inliers,
        window_origin=pair.window_origin,
        levels=levels,
        matcher=None if external is None else external[1],
        estimation=estimator_use(profile.estimation),
    )
    return candidate, outcome
