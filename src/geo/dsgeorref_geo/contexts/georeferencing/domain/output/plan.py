"""The output grid of an accepted homography (EPIC-044 Lote 1): the `output-grid` 1.0.0
document the renderer follows (Lote 2).

Two grids, each to be rendered straight from the original photo, in one resampling:
- technical, the canonical one: the homography's map CRS (metres, the CRS the SGV
  measured in), or the one the profile asks for (`Transforms.technical`), pixel of the
  native resolution;
- delivery: EPSG:4674 (longitude, latitude in degrees), pixel sizes in degrees that keep
  the same ground resolution at the footprint's centre, along each axis.
Both cover the photo's whole footprint, margins included: the outline is densified, so the
curved edges of the delivery footprint stay inside too. Nothing of the photo is clipped.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from ..homography.spaces import Homography
from .capture import CaptureMetadata
from .grid import Grid, OutputRefused, Transform, boundary, snapped, to_map
from .profile import OutputProfile
from .resolution import Measured, measure

GRID_SCHEMA_VERSION = "1.0.0"
STEP_DEG = 1e-4


class Renderable(Protocol):
    """What the output needs of its source: an estimated homography candidate (BC-006),
    or, for a development demonstration only, a homography fitted to ground truth."""

    @property
    def candidate_id(self) -> str: ...

    @property
    def homography(self) -> Homography | None: ...

    @property
    def target_size(self) -> tuple[int, int]: ...

    @property
    def target_sha256(self) -> str: ...


@dataclass(frozen=True)
class Technical:
    """A technical CRS other than the homography's map CRS, and the way to and from it."""

    crs: str
    from_map: Transform
    to_map: Transform


@dataclass(frozen=True)
class Transforms:
    """Between the homography's map CRS (technical) and the delivery CRS (lon, lat);
    `technical` when the technical grid has a CRS of its own."""

    to_delivery: Transform
    to_technical: Transform
    technical: Technical | None = None

    def technical_crs(self, map_crs: str) -> str:
        return map_crs if self.technical is None else self.technical.crs


def _grid_document(grid: Grid, axis_order: str, unit: str) -> dict[str, Any]:
    return {
        "crs": grid.crs,
        "axis_order": axis_order,
        "unit": unit,
        "pixel_anchor": "area",
        "geotransform": grid.geotransform(),
        "width": grid.width,
        "height": grid.height,
        "pixel_size": [grid.pixel_x, grid.pixel_y],
    }


def _degrees(pixel_m: float, centre: tuple[float, float], crs: Transforms) -> tuple[float, float]:
    """Pixel sizes in degrees with the ground resolution of `pixel_m` at `centre`."""
    lon, lat = (np.array([v]) for v in centre)
    sizes = []
    for dlon, dlat in ((STEP_DEG, 0.0), (0.0, STEP_DEG)):
        east, north = crs.to_technical(
            np.concatenate([lon, lon + dlon]), np.concatenate([lat, lat + dlat])
        )
        metres = float(np.hypot(east[1] - east[0], north[1] - north[0])) / STEP_DEG
        sizes.append(round(pixel_m / metres, 14))
    return sizes[0], sizes[1]


def grids(
    candidate: Renderable, profile: OutputProfile, measured: Measured, crs: Transforms
) -> tuple[Grid, Grid]:
    homography = candidate.homography
    if homography is None:
        raise OutputRefused("candidato sem homografia: nada a renderizar")
    size = candidate.target_size
    east, north = to_map(homography, *boundary(size, profile.edge_samples))
    pixel = measured.pixel_m
    if crs.technical is None:
        technical = snapped(homography.frame.crs, east, north, pixel, pixel)
    else:
        moved = crs.technical.from_map(east, north)
        technical = snapped(crs.technical.crs, *moved, pixel, pixel)
    lon, lat = crs.to_delivery(east, north)
    centre = crs.to_delivery(*to_map(homography, np.array([size[0] / 2]), np.array([size[1] / 2])))
    dlon, dlat = _degrees(pixel, (float(centre[0][0]), float(centre[1][0])), crs)
    return technical, snapped(profile.delivery_crs, lon, lat, dlon, dlat)


def _resolution(
    measured: Measured, profile: OutputProfile, capture: CaptureMetadata | None
) -> dict[str, Any]:
    expected = None if capture is None else capture.expected_gsd_m()
    divergence = None if expected is None else abs(measured.gsd_median - expected) / expected
    warnings = []
    if divergence is not None and divergence > profile.resolution.expected_gsd_tolerance:
        warnings.append(
            f"a resolução medida ({measured.gsd_median:.3f} m) diverge da esperada pelos "
            f"metadados de captura ({expected:.3f} m) em {divergence:.0%}"
        )
    return {
        "policy": profile.resolution.policy,
        "measured_gsd_m": {
            "min": round(measured.gsd_min, 6),
            "median": round(measured.gsd_median, 6),
            "max": round(measured.gsd_max, 6),
        },
        "pixel_size_m": measured.pixel_m,
        "reduction_ratio_max": round(measured.reduction_max, 6),
        "upsampling_ratio_max": round(measured.upsampling_max, 6),
        "expected_gsd_m": None if expected is None else round(expected, 6),
        "expected_divergence": None if divergence is None else round(divergence, 6),
        "warnings": warnings,
    }


def output_grid(
    candidate: Renderable,
    candidate_sha256: str,
    profile: OutputProfile,
    capture: CaptureMetadata | None,
    crs: Transforms,
) -> dict[str, Any]:
    """The output-grid document of an estimated candidate, or OutputRefused."""
    if candidate.homography is None:
        raise OutputRefused("candidato sem homografia: nada a renderizar")
    measured = measure(candidate.homography, candidate.target_size, profile.resolution)
    technical, delivery = grids(candidate, profile, measured, crs)
    photo: Mapping[str, Any] = {
        "sha256": candidate.target_sha256,
        "width": candidate.target_size[0],
        "height": candidate.target_size[1],
        "pixel_space": "target_pixel_corner_origin",
    }
    return {
        "schema_version": GRID_SCHEMA_VERSION,
        "profile": profile.reference(),
        "candidate": {"candidate_id": candidate.candidate_id, "sha256": candidate_sha256},
        "photo": dict(photo),
        "technical": _grid_document(technical, "easting_northing", "metre"),
        "delivery": _grid_document(delivery, "longitude_latitude", "degree"),
        "resolution": _resolution(measured, profile, capture),
    }
