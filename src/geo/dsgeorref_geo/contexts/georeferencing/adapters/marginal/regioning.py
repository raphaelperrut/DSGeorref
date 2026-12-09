"""Cut the regions of the margin of a photo (EPIC-048 Lote 1, REQ-MTD-001).

1. The analysis mask must be the photo's (SHA-256 and size) and its class raster the one
   its document names (EPIC-045).
2. The classes are brought to the working size by area average, and a working pixel
   with any `marginal_metadata` in it is marked (a thin stroke is never lost).
3. Marks closer than `join_px` are grouped (dilation, then 8-connected groups); a group
   is the box of its own marked pixels, grown by `pad_px`; groups under `min_area_px`
   marked pixels are dust.
4. Each region is cut from the photo at its own resolution, as 8-bit grey (the mean of
   its first three bands, scaled by its data type: no stretch), into `<id>.png`. A box
   is a rectangle and may cross the edge of the terrain (a scan is slightly turned): the
   pixels the mask calls terrain take the median tone of the rest of the crop, so
   nothing of the terrain is ever read.
5. `regions.json` (marginal-regions 1.0.0) lists them. The photo is only read and its
   SHA-256 is checked before and after; a folder that already has regions.json is never
   written again.
"""

import json
import math
import warnings
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.errors import NotGeoreferencedWarning
from rasterio.windows import Window

from ...domain import marginal as mg
from ...domain import masking as mk
from ..masking.building import SCALES, file_sha256
from ..masking.reading import MaskUnusable, checked_raster, mask_reference

DOCUMENT = "regions.json"
Box = tuple[int, int, int, int]


def _size(photo: Path) -> tuple[int, int, str]:
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(photo) as src,
    ):
        return src.width, src.height, str(src.dtypes[0])


def _marked(raster: Path, size: tuple[int, int], working_px: int) -> NDArray[np.bool_]:
    factor = max(size) / working_px if max(size) > working_px else 1.0
    shape = (max(1, round(size[1] / factor)), max(1, round(size[0] / factor)))
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(raster) as src,
    ):
        marked = np.where(src.read(1) == mk.METADATA, 255, 0).astype(np.uint8)
    reduced = cv2.resize(marked, (shape[1], shape[0]), interpolation=cv2.INTER_AREA)
    return np.asarray(reduced > 0, np.bool_)


def group(
    marked: NDArray[np.bool_], size: tuple[int, int], settings: mg.RegionSettings
) -> list[Box]:
    """The boxes, in photo pixels, of the groups of marks."""
    rows, cols = marked.shape
    sx, sy = size[0] / cols, size[1] / rows
    kernel = np.ones((2 * settings.join_px + 1,) * 2, np.uint8)
    joined = cv2.dilate(marked.astype(np.uint8), kernel)
    count, labels = cv2.connectedComponents(joined, connectivity=8)
    boxes = []
    for label in range(1, count):
        ys, xs = np.nonzero((labels == label) & marked)
        if ys.size < settings.min_area_px:
            continue
        pad = settings.pad_px
        x0, x1 = max(0, math.floor((xs.min() - pad) * sx)), math.ceil((xs.max() + 1 + pad) * sx)
        y0, y1 = max(0, math.floor((ys.min() - pad) * sy)), math.ceil((ys.max() + 1 + pad) * sy)
        boxes.append((x0, y0, min(size[0], x1), min(size[1], y1)))
    return mg.reading_order(boxes, *size)


def _crop(photo: Path, raster: Path, box: Box, dtype: str, out: Path) -> dict[str, Any]:
    x0, y0, x1, y1 = box
    window = Window(x0, y0, x1 - x0, y1 - y0)
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(photo) as src,
        rasterio.open(raster) as classes,
    ):
        data = src.read(list(range(1, min(src.count, 3) + 1)), window=window)
        terrain = classes.read(1, window=window) == mk.TERRAIN
    gray = np.clip(np.round(data.astype(float).mean(axis=0) * SCALES[dtype]), 0, 255)
    if terrain.any():  # only the margins: the terrain in the box is the margin's tone
        gray[terrain] = np.median(gray[~terrain]) if (~terrain).any() else 255
    if not cv2.imwrite(str(out), np.asarray(gray, np.uint8)):
        raise OSError(f"não foi possível gravar {out.name}")
    return {"name": out.name, "sha256": file_sha256(out), "width": x1 - x0, "height": y1 - y0}


def _photo_of(photo: Path, folder: Path) -> tuple[dict[str, Any], str, Path, str]:
    found = mask_reference(folder)
    named = found["document"]["photo"]
    width, height, dtype = _size(photo)
    if dtype not in SCALES:
        raise mk.MaskRefused(f"tipo de dado sem escala de tons conhecida: {dtype}")
    if file_sha256(photo) != named["sha256"]:
        raise MaskUnusable("a máscara é de outra foto (SHA-256)")
    if (named["width"], named["height"]) != (width, height):
        raise MaskUnusable("a máscara tem outro tamanho que a foto")
    raster = checked_raster(folder, found["document"])
    return dict(named), found["sha256"], raster, dtype


def cut_regions(
    photo: Path, folder: Path, out: Path, settings: mg.RegionSettings | None = None
) -> dict[str, Any]:
    """Write the crops and regions.json of the margins of `photo` (mask in `folder`)."""
    settings = settings or mg.RegionSettings()
    named, mask_sha, raster, dtype = _photo_of(photo, folder)
    if (out / DOCUMENT).exists():
        raise mk.MaskRefused("regions.json já existe no destino: nunca é sobrescrito")
    size = (int(named["width"]), int(named["height"]))
    marked = _marked(raster, size, settings.working_px)
    out.mkdir(parents=True, exist_ok=True)
    regions = []
    for number, box in enumerate(group(marked, size, settings), start=1):
        rid = f"r{number:03d}"
        regions.append(
            {
                "id": rid,
                "box": list(box),
                "side": mg.side_of(box, *size),
                "orientation": mg.orientation(box),
                "crop": _crop(photo, raster, box, dtype, out / f"{rid}.png"),
            }
        )
    if file_sha256(photo) != named["sha256"]:
        raise mk.MaskRefused("a foto mudou enquanto as regiões eram cortadas")
    scale = size[0] / marked.shape[1]
    document = mg.regions_document(named, mask_sha, settings, scale, regions)
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    (out / DOCUMENT).write_text(text, encoding="utf-8")
    return document
