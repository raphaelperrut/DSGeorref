"""Balanced tiles of a pyramid level and the reconciliation of their features (EPIC-047
Lote 1, ADR-044, REQ-MAT-001).

A level larger than one tile is cut into the fewest tiles of at most `tile_px` per side,
of balanced sizes (no thin remainder strip: the tiles adapt to the image). Each tile has
a *core*; the cores partition the level exactly (every pixel, and every point, belongs to
one core: half-open intervals, the last one closed on the far edge). A tile is read with
`overlap` pixels around its core, clipped to the image, so a feature near a core edge
still sees its neighbourhood; a feature is kept only by the tile whose core holds it, so
the overlaps never duplicate. Tile coordinates are level coordinates minus the tile's
origin (corner convention).
"""

import math
from dataclasses import dataclass

from ..homography.errors import GeoreferencingError


@dataclass(frozen=True)
class Tile:
    core: tuple[int, int, int, int]  # x0, y0, x1, y1 (level pixels, x1 and y1 excluded)
    window: tuple[int, int, int, int]  # what is read: the core plus the overlap, clipped
    last: tuple[bool, bool]  # whether the core touches the far edge in x, in y

    def owns(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.core
        in_x = x0 <= x < x1 or (self.last[0] and x == x1)
        in_y = y0 <= y < y1 or (self.last[1] and y == y1)
        return in_x and in_y

    def to_tile(self, x: float, y: float) -> tuple[float, float]:
        return x - self.window[0], y - self.window[1]

    def to_level(self, x: float, y: float) -> tuple[float, float]:
        return x + self.window[0], y + self.window[1]


def _cuts(size: int, tile_px: int) -> list[int]:
    count = max(1, math.ceil(size / tile_px))
    return [round(i * size / count) for i in range(count + 1)]


def plan_tiles(width: int, height: int, tile_px: int, overlap: int) -> tuple[Tile, ...]:
    if width < 1 or height < 1 or tile_px < 1 or not 0 <= overlap <= tile_px // 2:
        raise GeoreferencingError("plano de tiles inválido")
    xs, ys = _cuts(width, tile_px), _cuts(height, tile_px)
    tiles = []
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            window = (
                max(0, x0 - overlap), max(0, y0 - overlap),
                min(width, x1 + overlap), min(height, y1 + overlap),
            )  # fmt: skip
            tiles.append(Tile((x0, y0, x1, y1), window, (i == len(xs) - 2, j == len(ys) - 2)))
    return tuple(tiles)


def owner(tiles: tuple[Tile, ...], x: float, y: float) -> Tile:
    """The tile whose core holds the level point (x, y)."""
    for tile in tiles:
        if tile.owns(x, y):
            return tile
    raise GeoreferencingError("ponto fora do nível")
