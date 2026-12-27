"""A delivered photo as a small picture to lay on the map of the screens (EPIC-034, ADR-085):
WebP, clear outside of the photo, over the same box of ground as its GeoTIFF. For looking, not
for measuring.
"""

import os
import threading
from pathlib import Path

import cv2
import numpy as np
import rasterio
from rasterio.enums import Resampling

LONGEST, LARGE, QUALITY, AT_ONCE = 900, 3000, 80, 2


def drawn(photo: Path, longest: int = LONGEST) -> bytes:
    with rasterio.open(photo) as src:
        shrink = max(1.0, max(src.width, src.height) / longest)
        size = max(1, round(src.height / shrink)), max(1, round(src.width / shrink))
        bands = [3, 2, 1] if src.count >= 3 else [1, 1, 1]
        pixels = src.read(bands, out_shape=(3, *size), resampling=Resampling.average)
        mask = src.dataset_mask(out_shape=size, resampling=Resampling.nearest)
    picture = np.dstack([*pixels, mask]).astype(np.uint8)
    done, data = cv2.imencode(".webp", picture, [cv2.IMWRITE_WEBP_QUALITY, QUALITY])
    if not done:
        raise ValueError(f"não deu para desenhar {photo.name}")
    return bytes(data)


class Pictures:
    """Makes the picture of a photo the first time someone looks, few at a time."""

    def __init__(self) -> None:
        self._few = threading.Semaphore(AT_ONCE)

    def __call__(self, photo: Path, out: Path, large: bool = False) -> Path | None:
        try:
            if out.is_file() and out.stat().st_mtime_ns >= photo.stat().st_mtime_ns:
                return out
            with self._few:
                data = drawn(photo, LARGE if large else LONGEST)
            out.parent.mkdir(parents=True, exist_ok=True)
            part = out.with_name(f"{out.name}.{threading.get_ident()}.parte")
            part.write_bytes(data)
            os.replace(part, out)
        except (OSError, ValueError, rasterio.errors.RasterioError):
            return None
        return out


picture = Pictures()  # the one of the server
