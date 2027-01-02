"""The two layers of the heat map of a photo, measured on what made its GeoTIFF (EPIC-038,
ADR-094 D1, D2, REQ-QUAL-003): the camera over the terrain for an orthophoto, the homography
for the others. `locate` is that, and nothing else of the photo is looked at.

The delivered extent is cut in cells. For each one whose centre falls in the photo:
- stretch: how much ground a photo pixel covers there, against the median of the photo, in per
  cent: +3 is a part drawn 3% larger. It is the ground area of the cell over the area its four
  corners make in the photo, so a slope counts as the terrain of that cell, not of one pixel;
- precision: the median error of the nearest control points that are close enough. The error of
  a point is the distance between where it is in the photo and where the GeoTIFF takes its
  ground position from, in metres. A cell with too few points near has no measure, and says so.

The points are the ones the matching kept: what they say is how well the photo fits them, not
the error against a survey.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .profile import HeatError, HeatProfile

Array = NDArray[np.float64]
Move = Callable[[Array, Array], tuple[Array, Array]]
BLOCK = 4096
STEPS, SIDE_POINTS = 12, 6  # of the outline


@dataclass(frozen=True)
class Placing:
    """How a photo became its GeoTIFF."""

    size: tuple[int, int]  # of the photo
    extent: tuple[float, float, float, float]  # west, south, east, north, of the delivery
    to_ground: Move  # delivery coordinates -> metres
    locate: Move  # metres -> photo position, NaN where there is none


@dataclass(frozen=True)
class Points:
    photo: Array  # (n, 2), pixels
    ground: Array  # (n, 2), metres


@dataclass(frozen=True)
class Field:
    stretch_pct: Array  # (rows, columns), from the north-west; NaN outside the photo
    precision_m: Array  # NaN outside the photo, and where no point is near
    inside: NDArray[np.bool_]
    errors_m: Array  # of each point
    gsd_m: float  # the median ground size of a photo pixel


def _areas(x: Array, y: Array) -> Array:
    """Of the cells between the nodes of a lattice."""
    ax, ay = x[1:, 1:] - x[:-1, :-1], y[1:, 1:] - y[:-1, :-1]
    bx, by = x[1:, :-1] - x[:-1, 1:], y[1:, :-1] - y[:-1, 1:]
    return np.asarray(np.abs(ax * by - ay * bx) / 2, np.float64)


def _lattice(placing: Placing, n: int) -> tuple[Any, Any]:
    west, south, east, north = placing.extent
    nodes = np.meshgrid(np.linspace(west, east, n + 1), np.linspace(north, south, n + 1))
    xs, ys = np.linspace(west, east, 2 * n + 1)[1::2], np.linspace(north, south, 2 * n + 1)[1::2]
    return nodes, np.meshgrid(xs, ys)


def _near(at: Array, points: Array, errors: Array, profile: HeatProfile, reach: float) -> Array:
    """The median error of the nearest points of each position of the photo."""
    found = np.full(len(at), np.nan)
    k = min(profile.nearest_points, len(points))
    if k < profile.min_points:
        return found
    for first in range(0, len(at), BLOCK):
        part = at[first : first + BLOCK]
        far = np.hypot(*(part[:, None, :] - points[None, :, :]).transpose(2, 0, 1))
        order = np.argpartition(far, k - 1, axis=1)[:, :k]
        close = np.take_along_axis(far, order, axis=1) <= reach
        enough = close.sum(axis=1) >= profile.min_points
        values = np.where(close, errors[order], np.nan)
        found[first : first + BLOCK][enough] = np.nanmedian(values[enough], axis=1)
    return found


def measure(placing: Placing, points: Points, profile: HeatProfile) -> Field:
    n, (width, height) = profile.cells_per_side, placing.size
    (gx, gy), (cx, cy) = _lattice(placing, n)
    east, north = placing.to_ground(gx, gy)
    px, py = placing.locate(east, north)
    centre_x, centre_y = placing.locate(*placing.to_ground(cx, cy))
    inside = (centre_x >= 0) & (centre_x <= width) & (centre_y >= 0) & (centre_y <= height)
    with np.errstate(divide="ignore", invalid="ignore"):
        gsd = np.sqrt(_areas(east, north) / _areas(px, py))
    inside &= np.isfinite(gsd)
    if not inside.any():
        raise HeatError("nenhum quadro da entrega cai dentro da foto")
    middle = float(np.median(gsd[inside]))
    at = np.c_[centre_x[inside], centre_y[inside]]
    errors = np.zeros(0)
    if len(points.photo):
        x, y = placing.locate(points.ground[:, 0], points.ground[:, 1])
        errors = np.hypot(x - points.photo[:, 0], y - points.photo[:, 1]) * middle
    known = np.isfinite(errors)
    reach = profile.reach_ratio * max(width, height)
    precision = np.full(inside.shape, np.nan)
    precision[inside] = _near(at, points.photo[known], errors[known], profile, reach)
    return Field(np.where(inside, (gsd / middle - 1) * 100, np.nan), precision, inside, errors,
                 middle)  # fmt: skip


def outline(placing: Placing, field: Field) -> list[list[float]] | None:
    """The edge of the photo on the ground, in the coordinates of the delivery: each position is
    sought from a plane fitted to the cells, corrected by how far it falls. None when the ground
    of the edge is not known."""
    n = field.inside.shape[0]
    _, (cx, cy) = _lattice(placing, n)
    x, y = placing.locate(*placing.to_ground(cx, cy))
    use = field.inside
    photo = np.c_[x[use], y[use], np.ones(int(use.sum()))]
    if len(photo) < 3:
        return None
    plane = np.linalg.lstsq(photo, np.c_[cx[use], cy[use]], rcond=None)[0]
    (width, height), t = placing.size, np.arange(SIDE_POINTS) / SIDE_POINTS
    zero, one = np.zeros_like(t), np.ones_like(t)
    wanted = np.r_[np.c_[t, zero], np.c_[one, t], np.c_[1 - t, one], np.c_[zero, 1 - t]]
    wanted = wanted * (width, height)
    found = np.c_[wanted, np.ones(len(wanted))] @ plane
    for _ in range(STEPS):
        at = np.c_[placing.locate(*placing.to_ground(found[:, 0], found[:, 1]))]
        found = found + (wanted - at) @ plane[:2]
    return found.tolist() if np.isfinite(found).all() else None
