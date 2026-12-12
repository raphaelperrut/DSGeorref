"""Elevation from a local mirror, in metres and with provenance (EPIC-058 Lote 2, D1, D2).

`ElevationReader(manifest)` opens a mirror written by `ops source-index` and refuses it
unless its class is `elevation`, with an encoding, a known licence and a rights record in
force. `window(bounds, target)` takes an area in the working CRS (the photo's, such as
EPSG:32723) and:
1. converts it to the mirror's CRS (EPSG:4326 for FathomDEM) and picks the tiles it
   touches; none at all is `no_coverage`;
2. assesses the CRS (EPIC-058 Lote 1): a known CRS is reprojected, never refused;
3. checks every tile against its SHA-256 (once per reader): a tile that is gone or
   changed is refused, never read;
4. mosaics the tiles over the area and turns stored values into metres with the declared
   encoding (FathomDEM: centimetres times 0.01), nodata as NaN.
The window answers `sample(east, north)` in the working CRS (bilinear) and carries the
coverage of the area and the provenance: provider, class, licence, attribution, rights,
encoding, the mirror's and each tile's SHA-256 and the CRS operation.
Every refusal is `MirrorRefused` with a code; the caller keeps going without elevation.
"""

import json
import math
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from affine import Affine
from numpy.typing import NDArray
from pyproj import Transformer
from rasterio.merge import merge

from ...domain.crs import EPSG
from ...domain.sources import (
    LocalMirror,
    Offer,
    ProviderCapabilities,
    SourceError,
    Tile,
    held,
    parse_mirror,
)
from ..crs import assess
from .indexing import file_sha256

GRID = 41  # points per side when measuring the coverage of an area


class MirrorRefused(SourceError):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code


@dataclass(frozen=True)
class ElevationWindow:
    values: NDArray[np.float64]  # metres, NaN where there is no data
    transform: Affine  # pixel corners in the mirror's CRS
    to_mirror: Transformer = field(repr=False)
    coverage: float  # share of the requested area with elevation
    provenance: dict[str, Any]

    def sample(self, east: NDArray[np.float64], north: NDArray[np.float64]) -> NDArray[Any]:
        """Bilinear elevation (m) at points of the working CRS; NaN outside or on nodata."""
        x, y = self.to_mirror.transform(np.asarray(east, float), np.asarray(north, float))
        inv, x, y = ~self.transform, np.asarray(x), np.asarray(y)
        col = inv.a * x + inv.b * y + inv.c - 0.5  # from pixel centres
        row = inv.d * x + inv.e * y + inv.f - 0.5
        c0, r0 = np.floor(col).astype(int), np.floor(row).astype(int)
        fc, fr = col - c0, row - r0
        height, width = self.values.shape
        inside = (c0 >= 0) & (r0 >= 0) & (c0 + 1 < width) & (r0 + 1 < height)
        c0, r0 = np.where(inside, c0, 0), np.where(inside, r0, 0)
        v = self.values
        z = (
            v[r0, c0] * (1 - fc) * (1 - fr)
            + v[r0, c0 + 1] * fc * (1 - fr)
            + v[r0 + 1, c0] * (1 - fc) * fr
            + v[r0 + 1, c0 + 1] * fc * fr
        )
        return np.where(inside, z, np.nan)


def _grid(bounds: tuple[float, float, float, float]) -> tuple[NDArray[Any], NDArray[Any]]:
    east, north = np.meshgrid(
        np.linspace(bounds[0], bounds[2], GRID), np.linspace(bounds[1], bounds[3], GRID)
    )
    return east.ravel(), north.ravel()


def _snapped(area: tuple[float, ...], grid: Affine) -> tuple[float, float, float, float]:
    """The area grown to whole pixels of the tiles' grid, plus one pixel each side, so the
    mosaic keeps the stored cells (no resampling) and bilinear works up to the edge."""
    size_x, size_y = grid.a, -grid.e
    left = grid.c + (math.floor((area[0] - grid.c) / size_x) - 1) * size_x
    right = grid.c + (math.ceil((area[2] - grid.c) / size_x) + 1) * size_x
    top = grid.f - (math.floor((grid.f - area[3]) / size_y) - 1) * size_y
    bottom = grid.f - (math.ceil((grid.f - area[1]) / size_y) + 1) * size_y
    return (left, bottom, right, top)


@dataclass(frozen=True)
class MirrorProvider:
    """A local mirror seen as a provider (EPIC-058 Lote 4): the same capability contract,
    and nothing to download, since its data is already here."""

    mirror: LocalMirror

    def capabilities(self) -> ProviderCapabilities:
        return self.mirror.capabilities

    def offers(self) -> list[Offer]:
        return []


class ElevationReader:
    def __init__(self, manifest: Path, today: date | None = None) -> None:
        self.folder = manifest.parent
        self.sha256 = file_sha256(manifest)[0]
        self.mirror: LocalMirror = parse_mirror(json.loads(manifest.read_text("utf-8")))
        asset_class = self.mirror.capabilities.classes[self.mirror.class_id]
        if asset_class.data_kind != "elevation" or asset_class.encoding is None:
            raise MirrorRefused("not_elevation", f"classe {asset_class.class_id} não é MDT")
        verdict = held(self.mirror.capabilities, self.mirror.class_id, today)
        if not verdict.downloadable:
            raise MirrorRefused(verdict.state, verdict.reason)
        self.encoding = asset_class.encoding
        self._verified: set[str] = set()

    def _verify(self, tile: Tile) -> Path:
        path = self.folder / tile.path
        if tile.tile_id in self._verified:
            return path
        if not path.is_file():
            raise MirrorRefused("tile_missing", f"tile {tile.tile_id} ausente em {tile.path}")
        sha, size = file_sha256(path)
        if (sha, size) != (tile.sha256, tile.size_bytes):
            raise MirrorRefused("tile_changed", f"tile {tile.tile_id} mudou desde o índice")
        self._verified.add(tile.tile_id)
        return path

    def _provenance(self, tiles: list[Tile], crs: dict[str, object]) -> dict[str, Any]:
        provider = self.mirror.capabilities
        asset_class = provider.classes[self.mirror.class_id]
        rights = asset_class.rights.document() if asset_class.rights else {}
        e = self.encoding
        return {
            "provider_id": provider.provider_id,
            "provider_version": provider.provider_version,
            "class_id": asset_class.class_id,
            "license": asset_class.license_id,
            "attribution": rights.get("attribution"),
            "rights": rights,
            "encoding": {
                "scale": e.scale,
                "offset": e.offset,
                "nodata": e.nodata,
                "unit": e.unit,
                "vertical_datum": e.vertical_datum,
            },
            "mirror_sha256": self.sha256,
            "tiles": [{"tile_id": t.tile_id, "sha256": t.sha256} for t in tiles],
            "crs": crs,
        }

    def window(self, bounds: tuple[float, float, float, float], target: str) -> ElevationWindow:
        """Elevation over `bounds` (left, bottom, right, top in `target`, an EPSG code)."""
        if not EPSG.match(target):
            raise ValueError(f"CRS de trabalho deve ser EPSG:<código>, não {target!r}")
        to_mirror = Transformer.from_crs(target, self.mirror.crs, always_xy=True)
        area = to_mirror.transform_bounds(*bounds, densify_pts=21)
        if not all(math.isfinite(v) for v in area):
            raise MirrorRefused("no_coverage", "a área não converte para o CRS do espelho")
        tiles = self.mirror.covering(area)
        if not tiles:
            raise MirrorRefused("no_coverage", "nenhum tile do espelho cobre a área")
        union = (
            min(t.bounds[0] for t in tiles),
            min(t.bounds[1] for t in tiles),
            max(t.bounds[2] for t in tiles),
            max(t.bounds[3] for t in tiles),
        )
        crs = assess(self.mirror.crs, union, target, declared=self.mirror.crs)
        if not crs.usable:
            raise MirrorRefused("crs_blocked", crs.reason)
        paths = [self._verify(t) for t in tiles]
        nodata = self.encoding.nodata
        with ExitStack() as stack:
            sources = [stack.enter_context(rasterio.open(p)) for p in paths]
            stored, transform = merge(
                sources, bounds=_snapped(area, sources[0].transform), nodata=nodata
            )
        values = stored[0].astype(np.float64)
        if nodata is not None:
            values[stored[0] == nodata] = np.nan
        values = values * self.encoding.scale + self.encoding.offset
        window = ElevationWindow(values, transform, to_mirror, 0.0, {})
        covered = float(np.mean(np.isfinite(window.sample(*_grid(bounds)))))
        provenance = self._provenance(tiles, crs.document())
        return ElevationWindow(values, transform, to_mirror, covered, provenance)
