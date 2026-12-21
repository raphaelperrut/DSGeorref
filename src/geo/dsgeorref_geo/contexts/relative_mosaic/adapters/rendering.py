"""The relative mosaic raster, its seams and its provenance (EPIC-098, ADR-073, REQ-MOS-006).

The analytical mosaic never blends: every pixel comes from one photo, the one that sees it
farthest from its frame border (nearest its centre, where the relief displaces least); the
other photos that also cover it stay in the stack. Seams are where the chosen photo changes.
Rendered at the photos' full resolution, strip by strip (the photos read once, in grey), as
a tiled GeoTIFF without a CRS (the mosaic is relative), nodata 0 (a valid 0 becomes 1), with
averaged overviews. The provenance is per tile: the photos that cover it (the stack) and how
many of its pixels each one gave. A blended picture is only the preview (JPEG, small); with
`dense`, the per-pixel source map is written too.
"""

import json
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning

from ..domain.graph import Matrix
from ..domain.profile import MosaicProfile
from .aligning import Photo

STRIP = 512
warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)  # relative: no CRS
PREVIEW_SIDE = 1600
NONE = 255


def _grey(path: Path) -> NDArray[np.uint8]:
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"foto ilegível: {path.name}")
    return np.asarray(image, np.uint8)


def full_matrices(to_frame: Mapping[str, Matrix], scale: int) -> dict[str, Matrix]:
    scaling = np.diag([float(scale), float(scale), 1.0])
    return {n: scaling @ m @ np.linalg.inv(scaling) for n, m in to_frame.items()}


def canvas(
    photos: Sequence[Photo], matrices: Mapping[str, Matrix], margin: float
) -> tuple[Matrix, int, int]:
    corners = []
    for photo in photos:
        width, height = photo.size
        m = int(margin * min(width, height))
        box = np.array(
            [[m, m], [width - m, m], [width - m, height - m], [m, height - m]], np.float64
        )
        corners.append(cv2.perspectiveTransform(box.reshape(-1, 1, 2), matrices[photo.name]))
    found = np.vstack(corners).reshape(-1, 2)
    x0, y0 = np.floor(found.min(0))
    x1, y1 = np.ceil(found.max(0))
    shift = np.array([[1.0, 0.0, -x0], [0.0, 1.0, -y0], [0.0, 0.0, 1.0]])
    return shift, int(x1 - x0), int(y1 - y0)


def _strip(
    images: Mapping[str, NDArray[np.uint8]],
    inverse: Mapping[str, Matrix],
    margin: float,
    top: int,
    rows: int,
    width: int,
) -> tuple[NDArray[np.uint8], NDArray[np.uint8], NDArray[np.uint32]]:
    """Pixels, chosen source index and stack bits (one bit per photo) of a strip."""
    gx, gy = np.meshgrid(
        np.arange(width, dtype=np.float64), np.arange(top, top + rows, dtype=np.float64)
    )
    best = np.zeros((rows, width), np.float32)
    out = np.zeros((rows, width), np.uint8)
    label = np.full((rows, width), NONE, np.uint8)
    stack = np.zeros((rows, width), np.uint32)
    for index, (name, image) in enumerate(images.items()):
        h, w = image.shape
        m = int(margin * min(w, h))
        mi = inverse[name]
        z = mi[2, 0] * gx + mi[2, 1] * gy + mi[2, 2]
        u = ((mi[0, 0] * gx + mi[0, 1] * gy + mi[0, 2]) / z).astype(np.float32)
        v = ((mi[1, 0] * gx + mi[1, 1] * gy + mi[1, 2]) / z).astype(np.float32)  # pixels
        weight = np.minimum.reduce([u - m, (w - m) - u, v - m, (h - m) - v])
        covers = (weight > 0) & (z > 0)
        if not covers.any():
            continue
        stack[covers] |= np.uint32(1 << index)
        chosen = covers & (weight > best)
        value = cv2.remap(image, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        best[chosen] = weight[chosen]
        out[chosen] = np.maximum(value[chosen], 1)
        label[chosen] = index
    return out, label, stack


def _tiles(
    label: NDArray[np.uint8],
    stack: NDArray[np.uint32],
    top: int,
    tile: int,
    names: Sequence[str],
    found: dict[tuple[int, int], dict[str, Any]],
) -> None:
    rows, width = label.shape
    for ty in range(top // tile, (top + rows - 1) // tile + 1):
        r0, r1 = max(ty * tile - top, 0), min((ty + 1) * tile - top, rows)
        for tx in range((width + tile - 1) // tile):
            c0, c1 = tx * tile, min((tx + 1) * tile, width)
            bits = int(np.bitwise_or.reduce(stack[r0:r1, c0:c1], axis=None))
            if not bits:
                continue
            entry = found.setdefault((tx, ty), {"stack": 0, "chosen": {}})
            entry["stack"] |= bits
            part = label[r0:r1, c0:c1]
            values, counts = np.unique(part[part != NONE], return_counts=True)
            for index, count in zip(values, counts, strict=True):
                name = names[int(index)]
                entry["chosen"][name] = entry["chosen"].get(name, 0) + int(count)


def provenance(
    found: Mapping[tuple[int, int], dict[str, Any]], names: Sequence[str], tile: int
) -> list[dict[str, Any]]:
    rows = []
    for (tx, ty), entry in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        rows.append(
            {
                "tile": [tx, ty],
                "pixels": [tx * tile, ty * tile, tile, tile],
                "stack": [n for i, n in enumerate(names) if entry["stack"] >> i & 1],
                "chosen": dict(sorted(entry["chosen"].items())),
            }
        )
    return rows


def render(
    photos: Sequence[Photo],
    matrices: Mapping[str, Matrix],
    profile: MosaicProfile,
    out: Path,
    dense: bool,
) -> dict[str, Any]:
    """Writes `mosaico.tif` (and `fontes.tif` when `dense`) in `out`; returns the canvas,
    the per-photo pixels chosen and the tile provenance."""
    shift, width, height = canvas(photos, matrices, profile.frame_margin_ratio)
    names = [p.name for p in photos]
    if len(names) > 32:
        raise ValueError("até 32 fotos por mosaico neste lote")
    images = {p.name: _grey(p.path) for p in photos}
    inverse = {n: np.linalg.inv(shift @ matrices[n]) for n in names}
    meta = {
        "driver": "GTiff",
        "width": width,
        "height": height,
        "count": 1,
        "dtype": "uint8",
        "nodata": 0,
        "tiled": True,
        "blockxsize": 512,
        "blockysize": 512,
        "compress": "deflate",
        "BIGTIFF": "IF_SAFER",
    }
    tiles: dict[tuple[int, int], dict[str, Any]] = {}
    chosen = dict.fromkeys(names, 0)
    with rasterio.open(out / "mosaico.tif", "w", **meta) as dst:
        labels = (
            rasterio.open(out / "fontes.tif", "w", **{**meta, "nodata": NONE}) if dense else None
        )
        for top in range(0, height, STRIP):
            rows = min(STRIP, height - top)
            pixels, label, stack = _strip(
                images, inverse, profile.frame_margin_ratio, top, rows, width
            )
            dst.write(pixels, 1, window=((top, top + rows), (0, width)))
            if labels is not None:
                labels.write(label, 1, window=((top, top + rows), (0, width)))
            _tiles(label, stack, top, profile.tile_px, names, tiles)
            for index, count in zip(
                *np.unique(label[label != NONE], return_counts=True), strict=True
            ):
                chosen[names[int(index)]] += int(count)
        if labels is not None:
            labels.close()
        dst.build_overviews([2, 4, 8, 16, 32], Resampling.average)
    return {
        "width": width,
        "height": height,
        "shift": shift.tolist(),
        "chosen": chosen,
        "tiles": provenance(tiles, names, profile.tile_px),
    }


def preview(mosaic: Path, out: Path) -> None:
    """The blended-looking small picture is only for viewing: the overviews average."""
    with rasterio.open(mosaic) as src:
        factor = max(src.width, src.height) / PREVIEW_SIDE
        shape = (max(1, int(src.height / factor)), max(1, int(src.width / factor)))
        small = src.read(1, out_shape=shape, resampling=Resampling.average)
    cv2.imwrite(str(out), small, [cv2.IMWRITE_JPEG_QUALITY, 88])


def write_json(path: Path, document: Any) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
