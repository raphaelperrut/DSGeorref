"""Robust homography between matched working pixels (EPIC-023 Lote 3, ADR-045, REQ-FS1-006).

USAC_MAGSAC is the estimator; RANSAC runs only when the profile names it, and nothing
falls back from one to the other or to a simpler model. Both are seeded with the
attempt's seed (REQ-SDR-001): MAGSAC through `UsacParams.randomGeneratorState` (the
`cv2.USAC_MAGSAC` flag ignores any seed), RANSAC through OpenCV's RNG.

Points are normalised by translation to their centroid, so coordinates stay small and
well conditioned while the threshold keeps its unit (working pixels). A configuration
whose points lie on a line on either side is degenerate: no homography exists for it.

How OpenCV runs each method is read from the implementation the candidate names
(`domain.homography.estimator`, EPIC-051): every setting maps to an OpenCV constant here,
and a setting this adapter does not know stops it, so code and record cannot diverge.
"""

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain.homography.estimator import IMPLEMENTATIONS
from ...domain.homography.profile import Estimation

Points = NDArray[np.float64]
Matrix = NDArray[np.float64]
COLLINEAR = 1e-6  # smallest/largest singular value of centred points (numerical guard)


@dataclass(frozen=True)
class Estimate:
    matrix: Matrix | None  # target working centre -> reference working centre
    inliers: NDArray[np.bool_]
    failure: tuple[str, str] | None


def _degenerate(points: Points) -> bool:
    centred = points - points.mean(axis=0)
    s = np.linalg.svd(centred, compute_uv=False)
    return bool(s[0] == 0 or s[-1] < COLLINEAR * s[0])


def _shift(offset: NDArray[np.float64]) -> Matrix:
    return np.array([[1.0, 0.0, offset[0]], [0.0, 1.0, offset[1]], [0.0, 0.0, 1.0]])


# What each recorded setting means for OpenCV (a missing value raises KeyError: a setting
# recorded but not implemented is a programming error, caught by the tests).
USAC = {
    "score": {"MAGSAC": cv2.SCORE_METHOD_MAGSAC},
    "local_optimization": {"SIGMA": cv2.LOCAL_OPTIM_SIGMA},
    "final_polisher": {"MAGSAC": cv2.MAGSAC},
    "sampler": {"UNIFORM": cv2.SAMPLING_UNIFORM},
}
FIXED = {
    "USAC_MAGSAC": {"seed": "usac_random_generator_state"},
    "RANSAC": {"refinement": "levenberg_marquardt_on_inliers", "seed": "opencv_rng"},
}
NORMALIZATION = "centroid_translation"


def _check(method: str) -> dict[str, str | bool]:
    settings = dict(IMPLEMENTATIONS[method].settings)
    known = set(FIXED[method]) | {"normalization"}
    if method == "USAC_MAGSAC":
        known |= set(USAC) | {"parallel"}
    fixed = {k: settings.get(k) for k in FIXED[method]}
    if set(settings) != known or fixed != FIXED[method]:
        raise ValueError(f"implementação de {method} fora do que este adaptador executa")
    if settings["normalization"] != NORMALIZATION:
        raise ValueError(f"normalização de {method} fora do que este adaptador executa")
    return settings


def _magsac(src: Points, dst: Points, profile: Estimation, seed: int) -> tuple[object, object]:
    settings = _check("USAC_MAGSAC")
    params = cv2.UsacParams()
    params.threshold = profile.threshold_px
    params.maxIterations = profile.max_iterations
    params.confidence = profile.confidence
    params.score = USAC["score"][str(settings["score"])]
    params.loMethod = USAC["local_optimization"][str(settings["local_optimization"])]
    params.final_polisher = USAC["final_polisher"][str(settings["final_polisher"])]
    params.sampler = USAC["sampler"][str(settings["sampler"])]
    params.isParallel = bool(settings["parallel"])  # recorded False: parallel is not reproducible
    params.randomGeneratorState = seed
    return cv2.findHomography(src.astype(np.float32), dst.astype(np.float32), params)


def _ransac(src: Points, dst: Points, profile: Estimation, seed: int) -> tuple[object, object]:
    _check("RANSAC")
    cv2.setRNGSeed(seed)
    return cv2.findHomography(
        src.astype(np.float32),
        dst.astype(np.float32),
        cv2.RANSAC,
        profile.threshold_px,
        maxIters=profile.max_iterations,
        confidence=profile.confidence,
    )


def estimate(src: Points, dst: Points, profile: Estimation, seed: int) -> Estimate:
    none = np.zeros(src.shape[0], bool)
    if src.shape[0] < profile.min_correspondences:
        detail = f"{src.shape[0]} correspondências; o perfil exige {profile.min_correspondences}"
        return Estimate(None, none, ("too_few_correspondences", detail))
    if _degenerate(src) or _degenerate(dst):
        return Estimate(None, none, ("degenerate_configuration", "pontos alinhados num dos lados"))
    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    run = _magsac if profile.method == "USAC_MAGSAC" else _ransac
    found, mask = run(src - cs, dst - cd, profile, seed)
    if found is None or mask is None:
        return Estimate(None, none, ("estimation_failed", f"{profile.method} não achou modelo"))
    matrix = _shift(cd) @ np.asarray(found, np.float64) @ _shift(-cs)
    return Estimate(matrix, np.asarray(mask).ravel().astype(bool), None)
