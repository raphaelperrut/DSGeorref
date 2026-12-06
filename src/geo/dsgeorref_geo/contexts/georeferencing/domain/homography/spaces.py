"""Coordinate spaces of a target-reference pair (ADR-041) and the projective homography.

Two spaces, never mixed:
- target pixel: column and row of the original target image, origin at the top-left
  corner of the first pixel, x to the right, y down;
- reference map: easting and northing in metres, in the EPSG CRS of the reference.

A `Homography` maps the first into the second. It is stored normalised (h33 = 1), must be
finite and invertible, and refuses to map a point on or beyond its horizon line (w <= 0),
where a projective map flips: that is a degenerate candidate, never a coordinate.
"""

import math
import re
from dataclasses import dataclass

from .errors import GeoreferencingError

EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")
TINY = 1e-12
Matrix = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]


@dataclass(frozen=True)
class MapFrame:
    """The reference map frame: EPSG CRS, axis order easting-northing, unit metre."""

    crs: str

    def __post_init__(self) -> None:
        if not EPSG.match(self.crs):
            raise GeoreferencingError(f"CRS ausente ou ambíguo: {self.crs!r} (use EPSG:<código>)")


def _det(m: Matrix) -> float:
    (a, b, c), (d, e, f), (g, h, i) = m
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _values(rows: object) -> list[float]:
    """The nine numbers of a 3x3 nested list, row by row."""
    if not isinstance(rows, (list, tuple)) or len(rows) != 3:
        raise GeoreferencingError("homografia deve ser 3x3")
    values: list[float] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise GeoreferencingError("homografia deve ser 3x3")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in row):
            raise GeoreferencingError("homografia com valor não numérico")
        values += [float(v) for v in row]
    return values


@dataclass(frozen=True)
class Homography:
    """Target pixel -> reference map coordinates of `frame`."""

    matrix: Matrix
    frame: MapFrame

    @classmethod
    def of(cls, rows: object, frame: MapFrame) -> "Homography":
        values = _values(rows)
        if not all(math.isfinite(v) for v in values) or abs(values[8]) < TINY:
            raise GeoreferencingError("homografia não finita ou com h33 nulo")
        n = [v / values[8] for v in values]
        matrix: Matrix = ((n[0], n[1], n[2]), (n[3], n[4], n[5]), (n[6], n[7], n[8]))
        if abs(_det(matrix)) < TINY:
            raise GeoreferencingError("homografia não inversível")
        return cls(matrix, frame)

    def apply(self, column: float, row: float) -> tuple[float, float]:
        """(easting, northing) of a target pixel position."""
        (a, b, c), (d, e, f), (g, h, i) = self.matrix
        w = g * column + h * row + i
        if w <= TINY:
            raise GeoreferencingError("ponto além do horizonte da homografia (w <= 0)")
        return (a * column + b * row + c) / w, (d * column + e * row + f) / w

    def rows(self) -> list[list[float]]:
        return [list(r) for r in self.matrix]
