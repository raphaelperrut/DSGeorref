"""The relative mosaic raster, its seams and its provenance (EPIC-098, ADR-073, REQ-MOS-006).

The analytical mosaic never blends: every pixel comes from one photo, the one that sees it
farthest from its frame border (nearest its centre, where the relief displaces least); the
other photos that also cover it stay in the stack. Seams are where the chosen photo changes.
Rendered at the photos' full resolution, tile by tile and out of core (`materializing`), as
a tiled GeoTIFF without a CRS (the mosaic is relative), nodata 0 (a valid 0 becomes 1), with
averaged overviews. The provenance is per tile and per region; with `dense`, the per-pixel
source map too. A blended picture is only the preview (JPEG, small).
"""

import json
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning

from ..domain.graph import Matrix
from ..domain.profile import MosaicProfile
from .aligning import Photo
from .materializing import Source, materialize

warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)  # relative: no CRS
PREVIEW_SIDE = 1600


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


def render(
    photos: Sequence[Photo],
    matrices: Mapping[str, Matrix],
    profile: MosaicProfile,
    out: Path,
    options: Mapping[str, Any],
) -> dict[str, Any]:
    """The whole mosaic materialized in `out` (`mosaico.tif`, and `fontes.tif` when
    `options["dense"]`), out of core, under `options["quota_bytes"]`."""
    shift, width, height = canvas(photos, matrices, profile.frame_margin_ratio)
    sources = [Source(p.name, p.path, p.size, shift @ matrices[p.name]) for p in photos]
    made = materialize(
        sources,
        (width, height),
        {
            "tile_px": profile.tile_px,
            "margin": profile.frame_margin_ratio,
            "quota_bytes": options["quota_bytes"],
            "dense": options.get("dense"),
        },
        out,
    )
    return {"width": width, "height": height, "shift": shift.tolist(), **made}


def preview(mosaic: Path, out: Path) -> None:
    """The blended-looking small picture is only for viewing: the overviews average."""
    with rasterio.open(mosaic) as src:
        factor = max(src.width, src.height) / PREVIEW_SIDE
        shape = (max(1, int(src.height / factor)), max(1, int(src.width / factor)))
        small = src.read(1, out_shape=shape, resampling=Resampling.average)
    cv2.imwrite(str(out), small, [cv2.IMWRITE_JPEG_QUALITY, 88])


def write_json(path: Path, document: Any) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
