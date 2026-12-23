"""The pose of the camera from correspondences and a terrain model (EPIC-111 Lote 2, D4).

With the focal length known (a `fixed` camera profile), the pose is a PnP problem: ground
points (east, north and the terrain model's height) and where they fall in the photo. It is
solved with OpenCV's USAC_MAGSAC (the same robust estimator the homography uses), then
refined by Levenberg-Marquardt on the inliers. For an `estimated` profile, `focal_steps`
focal lengths between `min_px` and `max_px` are tried, and the one that keeps the most
inliers wins (then the smaller median reprojection error).

With `fit.refine` (ortho-profile 1.3.0) the pose is then refined together with the affinity of
the image, over every point (refining.py); the points it counts as used are the ones within
the threshold of the refined camera.

The ground points are centred on their mean before the fit, for numerical conditioning;
the pose returned is in world coordinates. Photo coordinates are pixel as area (ADR-041),
and the principal point is in the same convention, so nothing moves by half a pixel.
"""

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain.camera import CameraProfile, Fit, Pose, pose_of
from .refining import refined

Array = NDArray[np.float64]
MIN_POINTS = 6  # below this a robust PnP has nothing to vote with


@dataclass(frozen=True)
class PoseFit:
    pose: Pose | None
    focal_px: float
    used: int
    total: int
    median_px: float
    p90_px: float
    failure: str | None


def _usac(fit: Fit) -> cv2.UsacParams:
    params = cv2.UsacParams()
    params.threshold = fit.threshold_px
    params.confidence = fit.confidence
    params.maxIterations = fit.max_iterations
    params.sampler = cv2.SAMPLING_UNIFORM
    params.score = cv2.SCORE_METHOD_MAGSAC
    params.loMethod = cv2.LOCAL_OPTIM_SIGMA
    return params


def _attempt(
    world: Array, photo: Array, focal: float, principal: tuple[float, float], fit: Fit
) -> tuple[Array, Array, NDArray[np.intp], float, float] | None:
    k = np.array([[focal, 0.0, principal[0]], [0.0, focal, principal[1]], [0.0, 0.0, 1.0]])
    found, _, rvec, tvec, inliers = cv2.solvePnPRansac(world, photo, k, None, params=_usac(fit))
    if not found or inliers is None or len(inliers) < MIN_POINTS:
        return None
    kept = inliers.ravel().astype(np.intp)
    rvec, tvec = cv2.solvePnPRefineLM(world[kept], photo[kept], k, None, rvec, tvec)
    projected, _ = cv2.projectPoints(world[kept], rvec, tvec, k, None)
    errors = np.linalg.norm(projected.reshape(-1, 2) - photo[kept], axis=1)
    median, p90 = float(np.median(errors)), float(np.percentile(errors, 90))
    return np.asarray(rvec, float), np.asarray(tvec, float), np.asarray(kept, np.intp), median, p90


def fit_pose(
    photo_px: Array,
    world_xyz: Array,
    principal: tuple[float, float],
    profile: CameraProfile,
    fit: Fit,
) -> PoseFit:
    """`photo_px` (n x 2) and `world_xyz` (n x 3, east, north, height); rows with a height
    that is not finite (no terrain model there) are left out first."""
    ok = np.isfinite(world_xyz).all(axis=1) & np.isfinite(photo_px).all(axis=1)
    photo = np.ascontiguousarray(photo_px[ok], dtype=np.float64)
    origin = world_xyz[ok].mean(axis=0) if ok.any() else np.zeros(3)
    world = np.ascontiguousarray(world_xyz[ok] - origin, dtype=np.float64)
    total = len(photo)
    if total < MIN_POINTS:
        return PoseFit(None, profile.min_px, 0, total, np.nan, np.nan, "poucos pontos com altura")
    if profile.focal_px is not None:
        focals = [profile.focal_px]
    else:
        focals = list(np.linspace(profile.min_px, profile.max_px, fit.focal_steps))
    best: tuple[float, tuple[Array, Array, NDArray[np.intp], float, float]] | None = None
    for focal in focals:
        found = _attempt(world, photo, float(focal), principal, fit)
        if found is not None and (
            best is None or (len(found[2]), -found[3]) > (len(best[1][2]), -best[1][3])
        ):
            best = (float(focal), found)
    if best is None:
        return PoseFit(None, focals[0], 0, total, np.nan, np.nan, "o PnP não achou uma pose")
    focal, (rvec, tvec, kept, median, p90) = best
    rotation, _ = cv2.Rodrigues(rvec)
    centre = origin - rotation.T @ tvec.ravel()
    pose = pose_of(rotation, centre, focal, principal)
    if fit.refine is not None:
        pose, errors = refined(photo, world + origin, pose, fit.refine.robust_px)
        near = errors[errors <= fit.threshold_px]
        if near.size == 0:
            return PoseFit(None, focal, 0, total, np.nan, np.nan, "a câmera refinada não explica")
        median, p90 = float(np.median(near)), float(np.percentile(near, 90))
        return PoseFit(pose, focal, near.size, total, median, p90, None)
    return PoseFit(pose, focal, len(kept), total, median, p90, None)
