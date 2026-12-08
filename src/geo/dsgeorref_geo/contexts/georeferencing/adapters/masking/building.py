"""Build the analysis mask of a photo (EPIC-045 Lote 1, REQ-MSK-001).

1. The photo is read reduced (area average) so its largest side is `analysis_px`, as
   one 8-bit grey band (the mean of its first three bands, scaled by its data type: the
   tones keep their meaning, no stretch), and smoothed by a median filter.
2. The tone limits come from the core of the photo (domain/masking).
3. Empty: a tone below the dark limit or above the light limit, inside the band of
   `max_border_ratio` from the edges. The border is the empty region that reaches the
   edge of the photo, grown by `safety_px`.
4. Terrain is the largest connected region left; what else is left is enclosed by the
   border (fiducial marks, flight strips, dates, legends): marginal metadata.
5. Marks on the border itself, told by their contrast with the background around them,
   are marginal metadata too (Lote 2, see marking.py).
6. The classes are scaled back to the photo's own size (nearest) and written as one
   8-bit band GeoTIFF (DEFLATE, tiled, no georeferencing: photo pixel space), next to the
   `analysis-mask` 1.0.0 document. The photo is opened read-only and its SHA-256 is
   checked before and after.
"""

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning

from ...domain import homography as hg
from ...domain import masking as mk
from ..publication import write_request
from .marking import with_metadata
from .requesting import mask_request

CHUNK = 1 << 20
SCALES = {"uint8": 1.0, "uint16": 1 / 257.0}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def reduced_gray(path: Path, analysis_px: int) -> tuple[NDArray[np.uint8], tuple[int, int], float]:
    """The photo as 8-bit grey at the analysis scale, its size and the scale (photo
    pixels per analysis pixel)."""
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path) as src,
    ):
        dtype = str(src.dtypes[0])
        if dtype not in SCALES:
            raise hg.GeoreferencingError(f"tipo de dado sem escala de tons conhecida: {dtype}")
        scale = max(src.width, src.height) / analysis_px
        shape = (max(1, round(src.height / scale)), max(1, round(src.width / scale)))
        bands = min(src.count, 3)
        data = src.read(
            list(range(1, bands + 1)), out_shape=(bands, *shape), resampling=Resampling.average
        )
        size = (src.width, src.height)
    gray = np.clip(data.astype(float).mean(axis=0) * SCALES[dtype], 0, 255)
    return np.asarray(np.round(gray), np.uint8), size, max(scale, 1.0)


def classify(
    gray: NDArray[np.uint8], profile: mk.MaskProfile
) -> tuple[mk.model.Classes, tuple[float, float]]:
    """Classes at the analysis scale, and the tone limits used."""
    smooth = np.asarray(cv2.medianBlur(gray, profile.smoothing_px), np.uint8)
    dark, light = mk.tone_limits(smooth, profile)
    rows, cols = smooth.shape
    depth = round(profile.max_border_ratio * min(rows, cols))
    band = np.ones(smooth.shape, bool)
    band[depth : rows - depth, depth : cols - depth] = False
    empty = ((smooth < dark) | (smooth > light)) & band
    count, labels = cv2.connectedComponents(empty.astype(np.uint8), connectivity=8)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    border = np.isin(labels, edge[edge > 0])
    if profile.safety_px:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * profile.safety_px + 1,) * 2)
        border = cv2.dilate(border.astype(np.uint8), kernel).astype(bool)
    classes = np.full(smooth.shape, mk.EMPTY, np.uint8)
    count, found = cv2.connectedComponents((~border).astype(np.uint8), connectivity=4)
    regions: NDArray[np.int32] = np.asarray(found, np.int32)
    if count > 1:
        sizes = np.bincount(regions.ravel())
        sizes[0] = 0
        terrain = int(sizes.argmax())
        classes[(regions > 0) & (regions != terrain)] = mk.METADATA
        classes[regions == terrain] = mk.TERRAIN
    return classes, (dark, light)


def write_classes(path: Path, classes: mk.model.Classes, size: tuple[int, int]) -> None:
    full = cv2.resize(classes, size, interpolation=cv2.INTER_NEAREST)
    options: dict[str, Any] = {
        "driver": "GTiff",
        "width": size[0],
        "height": size[1],
        "count": 1,
        "dtype": "uint8",
        "tiled": True,
        "blockxsize": 512,
        "blockysize": 512,
        "compress": "DEFLATE",
    }
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(path, "w", **options) as dst,
    ):
        dst.update_tags(DSGEOREF_CLASSES=json.dumps(mk.CLASSES), DSGEOREF_PIXEL_SPACE="photo")
        dst.write(full, 1)


def build_mask(
    photo: Path, profile: mk.MaskProfile, out: Path, expected_sha256: str | None = None
) -> dict[str, Any]:
    """Write `analysis-mask.json` and `analysis-mask.tif` of `photo` in `out`."""
    sha = file_sha256(photo)
    if expected_sha256 is not None and sha != expected_sha256:
        raise mk.MaskRefused(f"foto com SHA-256 diferente do registrado: {photo.name}")
    gray, size, scale = reduced_gray(photo, profile.analysis_px)
    found, limits = classify(gray, profile)
    classes = with_metadata(gray, found, profile)
    if (out / "analysis-mask.json").exists():
        raise hg.GeoreferencingError("máscara já existe no destino: máscaras são imutáveis")
    out.mkdir(parents=True, exist_ok=True)
    raster = out / "analysis-mask.tif"
    write_classes(raster, classes, size)
    if file_sha256(photo) != sha:
        raise mk.MaskRefused("a foto mudou enquanto a máscara era feita")
    photo_doc = {"sha256": sha, "width": size[0], "height": size[1]}
    document = mk.mask_document(
        photo_doc,
        profile,
        limits,
        classes,
        scale,
        {"name": raster.name, "sha256": file_sha256(raster)},
    )
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    (out / "analysis-mask.json").write_text(text, encoding="utf-8")
    write_request(out, mask_request(document))
    return document
