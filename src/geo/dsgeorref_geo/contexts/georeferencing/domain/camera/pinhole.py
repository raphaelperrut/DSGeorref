"""The pinhole camera of a scanned aerial photo (EPIC-111 Lote 1, ADR-062).

World coordinates are (east, north, height) in a projected CRS in metres (the homography's
map CRS) with heights in metres. The camera frame is OpenCV's: x to the right of the photo,
y down the photo, z along the optical axis. A `Pose` holds the rotation from world to camera
and the centre of projection in the world. Photo coordinates follow ADR-041 (pixel as area:
the centre of pixel (i, j) is (i + 0.5, j + 0.5)), and the principal point is given in the
same convention, so nothing moves by half a pixel.

`project` takes ground points to the photo. `to_ground` takes photo points back to the ground
by intersecting each ray with a terrain model (`elevation(east, north)`, in metres), by
iteration from a flat plane. `tilt_deg` is the angle between the optical axis and the
vertical, and `altitude_m` is the height of the centre of projection.

`aspect` and `shear` (EPIC-112 Lote 3) are the affinity of the scanned image: a print that
shrank, or a scanner whose two axes differ, does not have square pixels. The row scale is
`focal_px * (1 + aspect)`, and `shear` is how much the column moves with the row. Without
them a pinhole camera forces a square image on the ground and bends the photo's edges by
tens of metres, which a homography does not (it absorbs the affinity).
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from ..homography.errors import GeoreferencingError

Array = NDArray[np.float64]
Elevation = Callable[[Array, Array], Array]


@dataclass(frozen=True)
class Pose:
    rotation: Array  # 3 x 3, world to camera
    centre: Array  # (east, north, height) of the centre of projection
    focal_px: float
    principal: tuple[float, float]  # (column, row), pixel as area
    aspect: float = 0.0  # row scale / column scale - 1
    shear: float = 0.0

    def project(self, east: Array, north: Array, height: Array) -> tuple[Array, Array]:
        world = np.stack([east, north, height]).reshape(3, -1) - self.centre.reshape(3, 1)
        camera = self.rotation @ world
        depth = camera[2]
        with np.errstate(divide="ignore", invalid="ignore"):
            x, y = camera[0] / depth, camera[1] / depth
            column = self.principal[0] + self.focal_px * (x + self.shear * y)
            row = self.principal[1] + self.focal_px * (1 + self.aspect) * y
        behind = depth <= 0
        return np.where(behind, np.nan, column), np.where(behind, np.nan, row)

    def rays(self, column: Array, row: Array) -> Array:
        """Unit directions in the world of the rays through the photo points (3 x n)."""
        y = (np.asarray(row, float).ravel() - self.principal[1]) / self.focal_px
        y = y / (1 + self.aspect)
        x = (np.asarray(column, float).ravel() - self.principal[0]) / self.focal_px
        x = x - self.shear * y
        camera = np.stack([x, y, np.ones_like(x)])
        world = self.rotation.T @ camera
        norm: Array = world / np.linalg.norm(world, axis=0)
        return norm

    def to_ground(
        self,
        column: Array,
        row: Array,
        elevation: Elevation,
        iterations: int = 8,
        start_m: float = 0.0,
    ) -> tuple[Array, Array]:
        """Where each ray meets the terrain; NaN when a ray points up or leaves the model."""
        directions = self.rays(column, row)
        down = directions[2] < 0
        height = np.full(directions.shape[1], start_m)
        east = north = np.full(directions.shape[1], np.nan)
        for _ in range(iterations):
            with np.errstate(divide="ignore", invalid="ignore"):
                scale = (height - self.centre[2]) / directions[2]
            east = self.centre[0] + scale * directions[0]
            north = self.centre[1] + scale * directions[1]
            height = np.asarray(elevation(east, north), float)
        ok = down & np.isfinite(height)
        return np.where(ok, east, np.nan), np.where(ok, north, np.nan)

    @property
    def tilt_deg(self) -> float:
        axis = self.rotation.T @ np.array([0.0, 0.0, 1.0])
        return float(np.degrees(np.arccos(np.clip(-axis[2], -1.0, 1.0))))

    @property
    def altitude_m(self) -> float:
        return float(self.centre[2])


def pose_of(
    rotation: object,
    centre: object,
    focal_px: float,
    principal: object,
    affinity: tuple[float, float] = (0.0, 0.0),
) -> Pose:
    r = np.asarray(rotation, float)
    c = np.asarray(centre, float)
    p = np.asarray(principal, float)
    if r.shape != (3, 3) or c.shape != (3,) or p.shape != (2,):
        raise GeoreferencingError("pose: rotação 3x3, centro 3 e ponto principal 2")
    if not (np.isfinite(r).all() and np.isfinite(c).all() and np.isfinite(p).all()):
        raise GeoreferencingError("pose: valores não finitos")
    if not np.allclose(r @ r.T, np.eye(3), atol=1e-6) or np.linalg.det(r) < 0:
        raise GeoreferencingError("pose: a rotação não é ortonormal própria")
    if not np.isfinite(focal_px) or focal_px <= 0:
        raise GeoreferencingError("pose: focal deve ser positiva")
    aspect, shear = (float(v) for v in affinity)
    if not np.max(np.abs(affinity)) < 0.5:  # nor NaN
        raise GeoreferencingError("pose: afinidade da imagem fora do possível")
    return Pose(r, c, float(focal_px), (float(p[0]), float(p[1])), aspect, shear)
