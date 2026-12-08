"""The independent COG validator (EPIC-044 Lote 2, ADR-042, REQ-ART-002): a raster is
called a COG only after it passes, under the versioned OutputProfile, in three dimensions.

- Structure: TIFF layout read from the bytes (layout.py); tiled with the profile's block;
  the profile's compression; the overviews the profile asks for, each half the previous;
  no nodata value and no alpha band; validity as a per-dataset internal mask.
- Space: with an expected grid, the same CRS, geotransform and size.
- Content: every block of every band and of the mask reads; the mask holds only 0 and 255;
  with a validity file, it is on the same grid and equal to the internal mask, block by
  block.
"""

from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import ColorInterp, MaskFlags
from rasterio.errors import RasterioError

from ...domain import output as out
from .layout import layout_problems

COMPRESSIONS = {"DEFLATE": "deflate", "JPEG": "jpeg"}
TOLERANCE = 1e-9


def _structure(
    src: rasterio.DatasetReader, profile: out.OutputProfile, compression: str, masked: bool
) -> list[str]:
    problems = []
    block = profile.cog.block_px
    if src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") != "COG":
        problems.append("o GDAL não reconhece o arquivo como COG")
    if any(shape != (block, block) for shape in src.block_shapes):
        problems.append(f"blocos diferentes de {block} x {block}")
    if (src.compression and src.compression.value.lower()) != COMPRESSIONS[compression]:
        problems.append(f"compressão diferente de {compression}")
    count = out.overview_count(src.width, src.height, profile.cog.overview_min_px)
    expected = [2**n for n in range(1, count + 1)]
    if any(src.overviews(b) != expected for b in src.indexes):
        problems.append(f"overviews {src.overviews(1)}, esperado {expected}")
    return problems + _semantics(src, masked)


def _semantics(src: rasterio.DatasetReader, masked: bool) -> list[str]:
    problems = []
    if src.nodata is not None:
        problems.append("tem valor de nodata (o perfil não usa)")
    if ColorInterp.alpha in src.colorinterp:
        problems.append("tem banda alpha (a validade é a máscara)")
    if masked and any(flags != [MaskFlags.per_dataset] for flags in src.mask_flag_enums):
        problems.append("sem máscara interna de validade por dataset")
    return problems


def _space(src: rasterio.DatasetReader, grid: out.Grid) -> list[str]:
    problems = []
    if src.crs is None or src.crs.to_string() != grid.crs:
        problems.append(f"CRS {src.crs}, esperado {grid.crs}")
    if (src.width, src.height) != (grid.width, grid.height):
        expected = f"{grid.width} x {grid.height}"
        problems.append(f"tamanho {src.width} x {src.height}, esperado {expected}")
    actual = src.transform.to_gdal()
    tolerance = TOLERANCE * max(1.0, abs(grid.x0), abs(grid.y0))
    if not np.allclose(actual, grid.geotransform(), rtol=0, atol=tolerance):
        problems.append(f"geotransform {list(actual)}, esperado {grid.geotransform()}")
    return problems


def _content(src: rasterio.DatasetReader, validity: Path | None) -> list[str]:
    other = None
    try:
        if validity is not None:
            other = rasterio.open(validity)
            if (other.crs, other.transform, other.shape) != (src.crs, src.transform, src.shape):
                return ["a máscara de validade em arquivo não está na mesma grade"]
        for _, window in src.block_windows(1):
            src.read(window=window)
            mask = src.read_masks(1, window=window)
            if not np.isin(mask, (0, 255)).all():
                return ["máscara com valores fora de 0 e 255"]
            if other is not None and not np.array_equal(other.read(1, window=window), mask):
                return ["a máscara em arquivo difere da máscara interna"]
    except RasterioError as error:
        return [f"bloco ilegível: {error}"]
    finally:
        if other is not None:
            other.close()
    return []


def validate_cog(
    path: Path,
    profile: out.OutputProfile,
    grid: out.Grid | None = None,
    validity: Path | None = None,
) -> list[str]:
    """Every problem of `path` as a COG of `profile`; empty when it passes."""
    problems = layout_problems(path)
    try:
        with rasterio.open(path) as src:
            problems += _structure(src, profile, profile.cog.compression, masked=True)
            if grid is not None:
                problems += _space(src, grid)
            problems += _content(src, validity)
    except RasterioError as error:
        problems.append(f"raster ilegível: {error}")
    return problems


def validate_validity(path: Path, profile: out.OutputProfile, grid: out.Grid | None) -> list[str]:
    """The validity mask file: a DEFLATE COG of one 8-bit band, 0 and 255 only."""
    problems = layout_problems(path)
    try:
        with rasterio.open(path) as src:
            problems += _structure(src, profile, "DEFLATE", masked=False)
            if (src.count, src.dtypes[0]) != (1, "uint8"):
                problems.append("a máscara de validade deve ter uma banda de 8 bits")
            if grid is not None:
                problems += _space(src, grid)
            for _, window in src.block_windows(1):
                if not np.isin(src.read(1, window=window), (0, 255)).all():
                    problems.append("máscara de validade com valores fora de 0 e 255")
                    break
    except RasterioError as error:
        problems.append(f"máscara ilegível: {error}")
    return problems
