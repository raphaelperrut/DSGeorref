"""Projective geometry the SGV gates share (EPIC-024 Lote 2), in the contract spaces.

Target pixels have y pointing down and maps have northing pointing up, so a faithful,
non-mirrored photo has a negative Jacobian determinant everywhere; a positive one is a
reflection, and a sign change inside the useful area is a foldover.
"""

import numpy as np
from numpy.typing import NDArray

from .errors import SgvError
from .evidence import Box

Matrix = NDArray[np.float64]
Points = NDArray[np.float64]


def project(h: Matrix, points: Points) -> tuple[Points, NDArray[np.bool_]]:
    """Mapped points and whether each lies before the horizon (w > 0)."""
    homogeneous = np.c_[points, np.ones(len(points))] @ h.T
    w = homogeneous[:, 2]
    ahead = w > 1e-12
    safe = np.where(ahead, w, 1.0)
    return homogeneous[:, :2] / safe[:, None], ahead


def jacobians(h: Matrix, points: Points) -> NDArray[np.float64]:
    """(n, 2, 2): d(easting, northing) / d(x, y) at each target point."""
    a, b, c = h[0]
    d, e, f = h[1]
    g, k, i = h[2]
    x, y = points[:, 0], points[:, 1]
    w = g * x + k * y + i
    u, v = a * x + b * y + c, d * x + e * y + f
    out = np.empty((len(points), 2, 2))
    with np.errstate(divide="ignore", invalid="ignore"):  # on the horizon: inf, then None
        out[:, 0, 0] = (a * w - u * g) / w**2
        out[:, 0, 1] = (b * w - u * k) / w**2
        out[:, 1, 0] = (d * w - v * g) / w**2
        out[:, 1, 1] = (e * w - v * k) / w**2
    return out


def area_of(size: tuple[int, int], border_ratio: float, mode: str, terrain: Box | None) -> Box:
    """The useful area the profile asks for: the band rectangle, or the mask's terrain
    (EPIC-050 Lote 4); with `analysis_mask` and no terrain, refused, never the band."""
    if mode == "border_band":
        return useful_area(size, border_ratio)
    if terrain is None:
        raise SgvError("o perfil mede a área útil pela máscara analítica: falta a da foto")
    x0, y0, x1, y1 = terrain
    w, h = size
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise SgvError("terreno da máscara fora da foto")
    return terrain


def useful_area(size: tuple[int, int], border_ratio: float) -> tuple[float, float, float, float]:
    """The analytic area of the photo: the image minus the border band (frame, fiducials)."""
    w, h = size
    margin = border_ratio * min(w, h)
    return margin, margin, w - margin, h - margin


def grid(area: tuple[float, float, float, float], n: int) -> Points:
    x0, y0, x1, y1 = area
    xs, ys = np.linspace(x0, x1, n), np.linspace(y0, y1, n)
    return np.array([(x, y) for y in ys for x in xs], float)


def corners(size: tuple[int, int]) -> Points:
    w, h = size
    return np.array([[0, 0], [w, 0], [w, h], [0, h]], float)


def polygon_area(points: Points) -> float:
    x, y = points[:, 0], points[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)


def convex_hull(points: Points) -> Points:
    """Andrew's monotone chain; fewer than 3 distinct points give an empty hull."""
    unique = sorted({(float(x), float(y)) for x, y in points})
    if len(unique) < 3:
        return np.zeros((0, 2))

    def half(sequence: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for p in sequence:
            while len(out) >= 2 and _cross(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    return np.array(half(unique) + half(unique[::-1]), float)


def _cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
