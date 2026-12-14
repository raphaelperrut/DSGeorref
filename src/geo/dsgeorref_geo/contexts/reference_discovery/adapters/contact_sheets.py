"""Contact sheets of photos (EPIC-054 Lote 3, D6): one PNG with a grid of thumbnails, each
named under it, in the order given, for a person to see at once whether a provisional
component holds photos that belong together. A photo that cannot be read is a grey tile
saying so; the sheet is still made."""

import math
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
from rasterio.errors import RasterioError

from .thumbnails import read_grey

COLUMNS, LABEL = 6, 22


def _tile(path: Path, size: int) -> tuple[np.ndarray, bool]:
    tile = np.full((size, size), 200, np.uint8)
    try:
        grey = read_grey(path, size)
    except (OSError, ValueError, RasterioError, cv2.error):
        cv2.putText(tile, "ilegivel", (8, size // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 0, 1)
        return tile, False
    height, width = grey.shape
    y, x = (size - height) // 2, (size - width) // 2
    tile[y : y + height, x : x + width] = grey
    return tile, True


def contact_sheet(photos: Sequence[tuple[str, Path]], size: int, out: Path) -> list[str]:
    """`photos`: (label, file). Writes the new PNG `out`; returns the labels unreadable."""
    columns = min(COLUMNS, max(1, math.ceil(math.sqrt(len(photos)))))
    rows = math.ceil(len(photos) / columns)
    cell = (size + LABEL, size)
    sheet = np.full((rows * cell[0], columns * cell[1]), 255, np.uint8)
    unreadable = []
    for i, (label, path) in enumerate(photos):
        tile, ok = _tile(path, size)
        top, left = (i // columns) * cell[0], (i % columns) * cell[1]
        sheet[top : top + size, left : left + size] = tile
        text = label if len(label) <= size // 7 else label[: size // 7 - 1] + "~"
        cv2.putText(sheet, text, (left + 4, top + size + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, 0, 1)
        if not ok:
            unreadable.append(label)
    if out.exists() or not cv2.imwrite(str(out), sheet):
        raise OSError(f"folha de contato não gravada: {out.name}")
    return unreadable
