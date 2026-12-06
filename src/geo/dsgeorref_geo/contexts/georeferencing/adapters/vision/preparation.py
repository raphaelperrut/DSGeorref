"""Photometric preparation and detection masks (EPIC-023 Lote 2, ADR-044).

CLAHE equalises local contrast (historical film and a modern pan band differ a lot);
invalid pixels stay at 0 and never receive features. The target loses a border band
(frame, fiducial marks, annotations); the reference loses a rim around its nodata, where
the edge itself would look like a feature.
"""

import cv2
import numpy as np
from numpy.typing import NDArray

Gray = NDArray[np.uint8]
Mask = NDArray[np.bool_]


def equalise(gray: Gray, valid: Mask, clahe: tuple[float, int] | None) -> Gray:
    if clahe is None:
        return gray
    clip, grid = clahe
    out = cv2.createCLAHE(clip, (grid, grid)).apply(gray)
    out[~valid] = 0
    return np.asarray(out, dtype=np.uint8)


def target_mask(valid: Mask, border_ratio: float) -> Gray:
    """255 where the target may hold features: valid and away from the border band."""
    mask = np.zeros(valid.shape, np.uint8)
    border = int(border_ratio * min(valid.shape))
    rows, cols = valid.shape
    mask[border : rows - border, border : cols - border] = 255
    mask[~valid] = 0
    return mask


def reference_mask(valid: Mask, erode_px: int) -> Gray:
    """255 where the reference may hold features: valid and `erode_px` away from nodata."""
    mask = valid.astype(np.uint8) * 255
    if erode_px == 0:
        return mask
    kernel = np.ones((erode_px, erode_px), np.uint8)
    return np.asarray(cv2.erode(mask, kernel, borderValue=0), dtype=np.uint8)
