"""Marginal metadata in the analysis mask (EPIC-045 Lote 2, REQ-MSK-002).

Outside the terrain, the border is not all empty: fiducial marks, flight strips, dates and
legends are printed or exposed on the frame and the film edge. They are kept (the photo
and the output never lose them) and told apart from the empty background, so a reviewer
can see them and no analysis takes them for terrain or for void.

A mark is what stands out from its own background, not a tone: a white cross on a black
frame and a black date on a white film edge both are marks, while the frame (1 to 3) and
the film edge (252 to 254) are background however dark or light. On the grey at the
analysis scale, before any smoothing (a median filter would erase a thin stroke):

1. the background of each pixel is the median of the `background_px` window around it
   (a median keeps the straight edge between frame and film edge where it is);
2. a candidate differs from its background by more than `contrast`, lies outside the
   terrain and farther than `terrain_guard_px` from it (the blurred transition between
   frame and terrain is not a mark);
3. groups smaller than `min_area_px` are dust, not marks; the rest grows by `grow_px`, so
   the class covers the whole stroke, and never into the terrain.

Regions the border encloses (Lote 1) stay metadata as well.
"""

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain import masking as mk


def _disk(radius: int) -> NDArray[np.uint8]:
    return np.asarray(cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2))


def marks(
    gray: NDArray[np.uint8], classes: mk.model.Classes, profile: mk.MaskProfile
) -> NDArray[np.bool_]:
    """Where the marks are, at the analysis scale (never on terrain)."""
    background = cv2.medianBlur(gray, profile.background_px)
    contrast = np.abs(gray.astype(np.int16) - background.astype(np.int16)) > profile.contrast
    terrain = (classes == mk.TERRAIN).astype(np.uint8)
    near = terrain.astype(bool)
    if profile.terrain_guard_px:
        near = cv2.dilate(terrain, _disk(profile.terrain_guard_px)).astype(bool)
    candidate = (contrast & ~near).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(candidate, connectivity=8)
    keep = np.zeros(count, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= profile.min_area_px
    found = np.asarray(keep[labels], np.uint8)
    if profile.grow_px:
        found = np.asarray(cv2.dilate(found, _disk(profile.grow_px)), np.uint8)
    return np.asarray(found.astype(bool) & (classes != mk.TERRAIN), np.bool_)


def with_metadata(
    gray: NDArray[np.uint8], classes: mk.model.Classes, profile: mk.MaskProfile
) -> mk.model.Classes:
    """`classes` with the marks moved from the empty border to marginal metadata."""
    out = classes.copy()
    out[marks(gray, classes, profile)] = mk.METADATA
    return out
