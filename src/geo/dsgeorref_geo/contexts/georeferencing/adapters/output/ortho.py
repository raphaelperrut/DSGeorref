"""The orthophoto of a photo (EPIC-111 Lote 4, ADR-062, D7, D8, REQ-ORT-003, REQ-ORT-004).

When the rule chose the orthophoto, each output pixel is sampled from the photo through
the camera instead of the homography: the centre of the pixel (for the delivery grid,
taken to the technical CRS first) gets its height from the terrain model (bilinear, in
metres, by the mirror's encoding), and the pose projects that ground point into the photo.
Still one resampling, straight from the original, pixel as area (ADR-041). A pixel with no
height or behind the camera is invalid, as one outside the photo.

The output grids are the homography's, so both products of a photo cover the same area,
at the same resolution, and only the chosen one is rendered (D7). The orthophoto carries
the licence and attribution of the terrain model (D8): in the tags of both COGs, in
`render.json` and in the provenance (the tiles as inputs, the licence as a policy).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

from ...domain import camera as cam
from ...domain import output as out

Array = Any
Locate = Callable[[Array, Array], tuple[Array, Array]]
MARGIN_M = 1000.0


class Window(Protocol):
    """What the renderer needs of a terrain model window (ElevationWindow)."""

    @property
    def provenance(self) -> dict[str, Any]: ...

    def sample(self, east: Array, north: Array) -> Array: ...


@dataclass(frozen=True)
class Product:
    """The rule's answer for a photo, with what the orthophoto needs when it was chosen.

    `window(bounds, crs)` reads the terrain model over the technical grid (left, bottom,
    right, top in its CRS)."""

    product: str  # orthophoto | homography
    reason: str
    pose: cam.Pose | None = None
    pose_sha256: str | None = None
    window: Callable[[tuple[float, float, float, float], str], Any] | None = field(
        default=None, repr=False
    )

    def document(self) -> dict[str, Any]:
        return {"product": self.product, "reason": self.reason, "camera_pose": self.pose_sha256}


def locator(
    grid: out.Grid,
    pose: cam.Pose,
    window: Window,
    to_technical: out.Transform | None = None,
) -> Locate:
    """Where, in the photo (corner origin), the centre of each output pixel comes from."""

    def locate(columns: Array, rows: Array) -> tuple[Array, Array]:
        x, y = grid.centres(columns, rows)
        if to_technical is not None:
            x, y = to_technical(x, y)
        shape = np.shape(x)
        height = window.sample(np.ravel(x), np.ravel(y))
        column, row = pose.project(np.ravel(x), np.ravel(y), np.asarray(height, float))
        return np.reshape(column, shape), np.reshape(row, shape)

    return locate


def area(
    grid: out.Grid, technical: out.Technical | None = None
) -> tuple[float, float, float, float]:
    """The technical grid's bounds in the homography's map CRS, with a margin."""
    left, bottom, right, top = grid.bounds()
    if technical is not None:
        xs, ys = technical.to_map(
            np.array([left, left, right, right]), np.array([bottom, top, bottom, top])
        )
        left, right = float(np.min(xs)), float(np.max(xs))
        bottom, top = float(np.min(ys)), float(np.max(ys))
    return left - MARGIN_M, bottom - MARGIN_M, right + MARGIN_M, top + MARGIN_M


def dem_summary(provenance: Mapping[str, Any]) -> dict[str, Any]:
    """What the orthophoto inherits of the terrain model (D8)."""
    return {
        "provider_id": provenance["provider_id"],
        "class_id": provenance["class_id"],
        "license": provenance["license"],
        "attribution": provenance["attribution"],
        "mirror_sha256": provenance["mirror_sha256"],
        "tiles": [dict(t) for t in provenance["tiles"]],
    }


def tags(dem: Mapping[str, Any] | None, product: Product) -> dict[str, str]:
    found = {"DSGEOREF_PRODUCT": product.product, "DSGEOREF_PRODUCT_REASON": product.reason}
    if dem is not None:
        found |= {
            "DSGEOREF_CAMERA_POSE_SHA256": str(product.pose_sha256),
            "DSGEOREF_DEM": f"{dem['provider_id']}/{dem['class_id']}",
            "DSGEOREF_DEM_MIRROR_SHA256": dem["mirror_sha256"],
            "DSGEOREF_DEM_LICENSE": str(dem["license"]),
            "DSGEOREF_DEM_ATTRIBUTION": str(dem["attribution"]),
        }
    return found


def lineage_of(dem: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The tiles as inputs and the licence as a policy of the provenance."""
    inputs = [
        {
            "role": "dem_tile",
            "name": f"{dem['provider_id']}/{t['tile_id']}",
            "sha256": t["sha256"],
            "origin": {"kind": "external", "id": f"{dem['provider_id']}:{t['tile_id']}"},
        }
        for t in dem["tiles"]
    ]
    policy = {
        "kind": "dem_license",
        "id": str(dem["license"]),
        "version": str(dem["class_id"]),
        "sha256": dem["mirror_sha256"],
    }
    return inputs, policy
