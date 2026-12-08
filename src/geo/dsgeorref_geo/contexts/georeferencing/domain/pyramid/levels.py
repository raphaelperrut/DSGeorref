"""The levels of the matching pyramid and the coordinates between them (EPIC-047 Lote 1,
ADR-041, ADR-044, REQ-MAT-001).

A level is a GSD. Its grid over an image is the image resampled by area: `width` and
`height` are the rounded products of the original size and the scale (native GSD over
level GSD), and the exact per-axis scale is what the rounding leaves (`width /
original width`). Coordinates are pixel corners (origin at the top-left corner of the
first pixel, ADR-041), so going from one grid to another is a pure scale, with no half
pixel: a centre-convention point (OpenCV) is the corner one minus 1/2.

A homography between a target grid and a reference grid at one level is carried to
another level by the two changes of scale: H_b = S_ref_b · S_ref_a⁻¹ · H_a · S_tgt_a ·
S_tgt_b⁻¹. Going there and back is the identity up to floating point.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from ..homography.errors import GeoreferencingError
from .settings import Pyramid

Matrix = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]
MIN_SIDE = 16


@dataclass(frozen=True)
class Grid:
    """An image of `original` size seen at one level."""

    width: int
    height: int
    scale_x: float  # level pixels per original pixel
    scale_y: float

    def to_level(self, x: float, y: float) -> tuple[float, float]:
        return x * self.scale_x, y * self.scale_y

    def to_original(self, x: float, y: float) -> tuple[float, float]:
        return x / self.scale_x, y / self.scale_y

    def matrix(self) -> Matrix:
        """Original corner → level corner."""
        return ((self.scale_x, 0.0, 0.0), (0.0, self.scale_y, 0.0), (0.0, 0.0, 1.0))


def grid(width: float, height: float, native_gsd_m: float, level_gsd_m: float) -> Grid:
    """The grid at `level_gsd_m` of an image `width` by `height` at `native_gsd_m`."""
    scale = native_gsd_m / level_gsd_m
    cols, rows = round(width * scale), round(height * scale)
    if cols < MIN_SIDE or rows < MIN_SIDE:
        raise GeoreferencingError("nível da pirâmide pequeno demais para casar")
    return Grid(cols, rows, cols / width, rows / height)


def plan_levels(
    coarse_gsd_m: float, pyramid: Pyramid | None, natives: Sequence[float]
) -> tuple[float, ...]:
    """The GSD of each level, coarse first. `natives`: the photo's and the reference's.

    The finest is the coarser native (decision D1); a coarse level already at or below it
    is the only level. Past `max_levels`, the last level jumps to the finest."""
    if pyramid is None:
        return (coarse_gsd_m,)
    if not natives or min(natives) <= 0:
        raise GeoreferencingError("GSD nativo ausente: a pirâmide não sabe onde parar")
    finest = max(natives)
    levels = [coarse_gsd_m]
    while levels[-1] > finest * (1 + 1e-9) and len(levels) < pyramid.max_levels:
        levels.append(max(levels[-1] / pyramid.factor, finest))
    if levels[-1] > finest * (1 + 1e-9) and pyramid.max_levels > 1:
        levels[-1] = finest
    return tuple(levels)


def _mul(a: Matrix, b: Matrix) -> Matrix:
    rows = [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return tuple(tuple(r) for r in rows)  # type: ignore[return-value]


def _inverse_scale(m: Matrix) -> Matrix:
    return ((1 / m[0][0], 0.0, 0.0), (0.0, 1 / m[1][1], 0.0), (0.0, 0.0, 1.0))


def rescale(h: Matrix, targets: tuple[Grid, Grid], references: tuple[Grid, Grid]) -> Matrix:
    """`h` from (target a → reference a) to (target b → reference b), corner convention,
    normalised so h33 = 1."""
    (ta, tb), (ra, rb) = targets, references
    out = _mul(
        _mul(_mul(rb.matrix(), _inverse_scale(ra.matrix())), h),
        _mul(ta.matrix(), _inverse_scale(tb.matrix())),
    )
    w = out[2][2]
    if not math.isfinite(w) or abs(w) < 1e-15:
        raise GeoreferencingError("homografia degenerada entre níveis")
    return tuple(tuple(v / w for v in row) for row in out)  # type: ignore[return-value]


def apply(h: Matrix, x: float, y: float) -> tuple[float, float]:
    w = h[2][0] * x + h[2][1] * y + h[2][2]
    if w <= 0:
        raise GeoreferencingError("ponto além do horizonte da homografia")
    return (h[0][0] * x + h[0][1] * y + h[0][2]) / w, (h[1][0] * x + h[1][1] * y + h[1][2]) / w
