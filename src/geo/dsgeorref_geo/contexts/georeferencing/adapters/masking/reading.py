"""Read an analysis mask for the matching (EPIC-045 Lote 2, ADR-042).

The matching looks for features only on terrain. The mask of a photo is trusted only if
it is the mask of that photo: the `analysis-mask` document must name the photo's SHA-256
and size, and the class raster must be the one the document names (SHA-256). Anything
else is refused, never replaced by the fixed border band.

The terrain is brought to the working size by area average and kept only where a working
pixel is terrain throughout: a working pixel that touches the border or a mark is out.
"""

import json
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.errors import NotGeoreferencedWarning

from ...domain import masking as mk
from .building import file_sha256

DOCUMENT, FULL = "analysis-mask.json", 255


class MaskUnusable(mk.MaskRefused):
    """The mask is not this photo's, or its files do not match its document."""


@dataclass(frozen=True)
class Terrain:
    working: NDArray[np.bool_]  # True where the matching may look, at the working size
    sha256: str  # of analysis-mask.json
    share: float  # terrain share the document reports


def mask_reference(folder: Path) -> dict[str, Any]:
    """The mask document of `folder` and its SHA-256, checked against its schema version."""
    path = folder / DOCUMENT
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise MaskUnusable(f"máscara ilegível: {error}") from error
    if not isinstance(document, dict) or document.get("schema_version") != (mk.MASK_SCHEMA_VERSION):
        raise MaskUnusable(f"máscara fora do contrato analysis-mask {mk.MASK_SCHEMA_VERSION}")
    return {"document": document, "sha256": file_sha256(path)}


def checked_raster(folder: Path, document: dict[str, Any]) -> Path:
    """The class raster `document` names in `folder`, checked by its SHA-256."""
    raster = folder / Path(document["raster"]["name"]).name
    if not raster.is_file() or file_sha256(raster) != document["raster"]["sha256"]:
        raise MaskUnusable("raster de classes ausente ou diferente do documento")
    return raster


def _check(document: dict[str, Any], folder: Path, photo: tuple[str, int, int]) -> Path:
    sha, width, height = photo
    named = document["photo"]
    if named["sha256"] != sha:
        raise MaskUnusable("a máscara é de outra foto (SHA-256)")
    if (named["width"], named["height"]) != (width, height):
        raise MaskUnusable("a máscara tem outro tamanho que a foto")
    return checked_raster(folder, document)


def read_terrain(folder: Path, photo: tuple[str, int, int], shape: tuple[int, int]) -> Terrain:
    """The terrain of the mask in `folder` for `photo` (SHA-256, width, height), at the
    working `shape` (rows, cols)."""
    found = mask_reference(folder)
    raster = _check(found["document"], folder, photo)
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(raster) as src,
    ):
        classes = src.read(1)
    terrain = np.where(classes == mk.TERRAIN, FULL, 0).astype(np.uint8)
    rows, cols = shape
    working = cv2.resize(terrain, (cols, rows), interpolation=cv2.INTER_AREA) == FULL
    share = float(found["document"]["areas"]["terrain"])
    return Terrain(np.asarray(working, np.bool_), found["sha256"], share)


def terrain_box(
    folder: Path, photo: tuple[str, int, int]
) -> tuple[tuple[float, float, float, float], str]:
    """The bounding box of the mask's terrain in original pixels (corner convention:
    x0, y0, x1, y1) and the mask document's SHA-256 (EPIC-050 Lote 4: the useful area
    of an SGV profile that measures on the mask)."""
    found = mask_reference(folder)
    raster = _check(found["document"], folder, photo)
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(raster) as src,
    ):
        classes = src.read(1)
    rows, cols = np.nonzero(classes == mk.TERRAIN)
    if rows.size == 0:
        raise MaskUnusable("a máscara não tem terreno")
    _sha, width, height = photo
    sx, sy = width / classes.shape[1], height / classes.shape[0]
    box = (
        float(cols.min()) * sx,
        float(rows.min()) * sy,
        float(cols.max() + 1) * sx,
        float(rows.max() + 1) * sy,
    )
    return box, str(found["sha256"])
