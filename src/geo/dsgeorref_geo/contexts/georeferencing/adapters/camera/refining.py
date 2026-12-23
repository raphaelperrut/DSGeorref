"""Refining a pose with the affinity of the scanned image (EPIC-112 Lote 3, ADR-062).

`refined(photo, world, pose, robust_px)`: Gauss-Newton with Levenberg damping over eight
numbers (rotation, centre, aspect, shear), with Cauchy weights, so that a wrong
correspondence has little say. The numeric Jacobian is enough: a few hundred points, and it
starts from the PnP's pose. The points are centred on their mean, as in the PnP."""

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain.camera import Pose, pose_of

Array = NDArray[np.float64]
STEPS = np.array([1e-6] * 3 + [0.05] * 3 + [1e-6] * 2)  # radians, metres, ratios
ROUNDS = 40
STILL_PX = 1e-4


def _pose(values: Array, start: Pose) -> Pose:
    rotation = np.asarray(cv2.Rodrigues(values[:3])[0], np.float64)
    affinity = (float(values[6]), float(values[7]))
    return Pose(rotation, values[3:6], start.focal_px, start.principal, *affinity)


def _errors(values: Array, start: Pose, photo: Array, world: Array) -> Array:
    column, row = _pose(values, start).project(world[:, 0], world[:, 1], world[:, 2])
    return np.stack([column - photo[:, 0], row - photo[:, 1]], axis=1)


def _cost(errors: Array, robust_px: float) -> float:
    if not np.isfinite(errors).all():
        return float("inf")
    return float(np.sum(np.log1p(np.sum(errors**2, axis=1) / robust_px**2)))


def refined(photo: Array, world: Array, start: Pose, robust_px: float) -> tuple[Pose, Array]:
    """The refined pose and each point's reprojection error (pixels)."""
    origin = world.mean(axis=0)
    local = world - origin
    rotation: Any = cv2.Rodrigues(start.rotation)[0]
    values = np.concatenate([rotation.ravel(), start.centre - origin, [start.aspect, start.shear]])
    errors = _errors(values, start, photo, local)
    cost, damping = _cost(errors, robust_px), 1e-3
    for _ in range(ROUNDS):
        moved = [_errors(values + step, start, photo, local) for step in np.diag(STEPS)]
        jacobian = np.stack([(m - errors).ravel() for m in moved], axis=1)
        weights = np.repeat(1 / (1 + np.sum(errors**2, axis=1) / robust_px**2), 2)
        normal = jacobian.T @ (weights[:, None] * jacobian)
        gradient = jacobian.T @ (weights * errors.ravel())
        damped = normal + damping * np.diag(np.diag(normal) + 1e-12)
        trial = values - np.linalg.solve(damped, gradient) * STEPS
        found = _errors(trial, start, photo, local)
        if (new := _cost(found, robust_px)) < cost:
            still = float(np.max(np.abs(found - errors))) < STILL_PX
            values, errors, cost, damping = trial, found, new, damping / 10
            if still:
                break
        else:
            damping *= 10
            if damping > 1e8:
                break
    best = _pose(values, start)
    pose = pose_of(
        best.rotation,
        best.centre + origin,
        best.focal_px,
        best.principal,
        (best.aspect, best.shear),
    )
    return pose, np.asarray(np.linalg.norm(errors, axis=1), np.float64)
