"""Apply an operator's correction to an analysis mask (EPIC-045 Lote 3, REQ-MSK-003).

The parent mask is checked (its document, by SHA-256, must be the one the correction
names; its class raster must be the one its document names) and only read; the photo is
never opened. Each polygon is burnt in order onto a copy of the classes, a pixel joining
it when its centre is inside (photo pixels, corner origin); the new raster and document
go to a folder that does not exist yet, so every version stays as it was written.
"""

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio import features
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import Affine

from ...domain import masking as mk
from ..publication import write_request
from .building import file_sha256, write_classes
from .reading import DOCUMENT, checked_raster, mask_reference
from .requesting import mask_request


def read_classes(folder: Path, document: dict[str, Any]) -> NDArray[np.uint8]:
    """The full-size classes of the mask in `folder`, its raster checked by SHA-256."""
    raster = checked_raster(folder, document)
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(raster) as src,
    ):
        return np.asarray(src.read(1), np.uint8)


def burn(classes: NDArray[np.uint8], correction: mk.Correction) -> tuple[NDArray[np.uint8], int]:
    """`classes` with the polygons applied in order, and how many pixels changed."""
    out = classes.copy()
    for polygon in correction.polygons:
        ring = [*polygon.points, polygon.points[0]]
        inside = features.rasterize(
            [({"type": "Polygon", "coordinates": [ring]}, 1)],
            out_shape=classes.shape,
            transform=Affine.identity(),
            all_touched=False,
            fill=0,
            dtype="uint8",
        ).astype(bool)
        out[inside] = polygon.value
    return out, int(np.count_nonzero(out != classes))


def correct_mask(parent: Path, correction_path: Path, out: Path) -> dict[str, Any]:
    """Write the corrected version of the mask in `parent` to `out`."""
    data = correction_path.read_bytes()
    correction = mk.parse_correction(json.loads(data))
    found = mask_reference(parent)
    document = found["document"]
    if found["sha256"] != correction.parent_sha256:
        raise mk.MaskRefused("a correção é de outra versão da máscara (parent_sha256)")
    correction.check_inside(document["photo"]["width"], document["photo"]["height"])
    if (out / DOCUMENT).exists():
        raise mk.MaskRefused("máscara já existe no destino: máscaras são imutáveis")
    before = read_classes(parent, document)
    classes, changed = burn(before, correction)
    record = {"sha256": hashlib.sha256(data).hexdigest(), "correction": correction}
    if not (classes == mk.TERRAIN).any():
        raise mk.MaskRefused("a correção não deixaria terreno nenhum")
    out.mkdir(parents=True, exist_ok=True)
    raster = out / "analysis-mask.tif"
    write_classes(raster, classes, (classes.shape[1], classes.shape[0]))
    reference = {"name": raster.name, "sha256": file_sha256(raster)}
    new = mk.corrected_document(document, classes, {**record, "changed_px": changed}, reference)
    text = json.dumps(new, indent=1, ensure_ascii=False) + "\n"
    (out / DOCUMENT).write_text(text, encoding="utf-8")
    write_request(out, mask_request(new, found["sha256"]))
    return new
