"""The preview of an analysis mask over its photo (EPIC-045 Lote 3, REQ-MSK-003).

A PNG for a person to check the mask at a glance: the photo reduced so its largest side
is `max_px` (area average, grey, no stretch), the empty border under a translucent red,
the marginal metadata under a translucent amber, the terrain as it is, and the edge of
the terrain as a thin cyan line. The photo must be the mask's (SHA-256) and is only read.
The report gives the scale (photo pixels per preview pixel), so a polygon drawn on the
preview becomes photo pixels by multiplying by it; the PNG is never overwritten.
"""

import warnings
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning

from ...domain import masking as mk
from .building import file_sha256, reduced_gray
from .reading import checked_raster, mask_reference

# BGR colour and opacity of each class drawn over the photo; terrain stays as it is.
TINTS = {mk.EMPTY: ((60, 60, 230), 0.45), mk.METADATA: ((0, 176, 255), 0.6)}
EDGE = (255, 220, 0)
LEGEND = {"empty_border": "vermelho", "marginal_metadata": "âmbar", "terrain_edge": "ciano"}


def _classes(folder: Path, document: dict[str, Any], shape: tuple[int, int]) -> NDArray[np.uint8]:
    raster = checked_raster(folder, document)
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(raster) as src,
    ):
        data = src.read(1, out_shape=shape, resampling=Resampling.nearest)
    return np.asarray(data, np.uint8)


def compose(gray: NDArray[np.uint8], classes: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """The preview image (BGR): tints over the grey photo and the terrain's edge."""
    image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR).astype(np.float32)
    for value, (colour, alpha) in TINTS.items():
        where = classes == value
        image[where] = image[where] * (1 - alpha) + np.array(colour, np.float32) * alpha
    terrain = (classes == mk.TERRAIN).astype(np.uint8)
    edge = cv2.morphologyEx(terrain, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    image[edge & (terrain > 0)] = EDGE
    return np.asarray(np.clip(np.rint(image), 0, 255), np.uint8)


def preview_mask(folder: Path, photo: Path, out: Path, max_px: int) -> dict[str, Any]:
    """Write the preview PNG of the mask in `folder` over `photo` to `out`."""
    found = mask_reference(folder)
    document = found["document"]
    if file_sha256(photo) != document["photo"]["sha256"]:
        raise mk.MaskRefused("a foto não é a da máscara (SHA-256)")
    if out.exists():
        raise mk.MaskRefused("o preview já existe no destino: nunca é sobrescrito")
    gray, size, _ = reduced_gray(photo, max_px)
    image = compose(gray, _classes(folder, document, gray.shape))
    out.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(out), image):
        raise OSError(f"não foi possível gravar {out.name}")
    return {
        "preview": out.name,
        "sha256": file_sha256(out),
        "width": int(image.shape[1]),
        "height": int(image.shape[0]),
        "scale": round(size[0] / image.shape[1], 6),
        "photo_sha256": document["photo"]["sha256"],
        "mask_sha256": found["sha256"],
        "version": len(document["corrections"]),
        "legend": dict(LEGEND),
    }
