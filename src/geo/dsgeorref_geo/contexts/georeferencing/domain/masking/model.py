"""The analysis mask of a photo (EPIC-045 Lotes 1 and 2, ADR-042, REQ-MSK-001/002).

The mask says, for every pixel of the photo, what the analysis may use; it never changes
the photo nor what the output shows (the output keeps the whole photo, margins included):
- `terrain` (0): the area the matching and the analysis work on;
- `empty_border` (1): frame, film edge and scanner background, without terrain;
- `marginal_metadata` (2): fiducial marks, flight strips, dates and legends, kept and
  told apart from the empty border (Lote 2, REQ-MSK-002): never terrain, never void.

Tones decide, measured on the photo itself: the core of the photo says what terrain
looks like, and a tone far below its dark quantile or far above its light quantile is
empty, however close to 0 or 255 it is. The border is the empty region that reaches the
edge of the photo, never deeper than the profile allows; dark terrain inside the photo,
not connected to the edge, stays terrain.

The `analysis-mask` 1.0.0 document names the photo (SHA-256 and size), the profile, the
algorithm, the tone limits, the depth of the border on each side (photo pixels), the share
of each class and the class raster (by SHA-256); `parent_sha256` and `corrections` are for
the operator's corrections (Lote 3).
"""

from collections.abc import Mapping
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..homography.errors import GeoreferencingError
from .profile import MaskProfile

MASK_SCHEMA_VERSION = "1.0.0"
TERRAIN, EMPTY, METADATA = 0, 1, 2
CLASSES = {"0": "terrain", "1": "empty_border", "2": "marginal_metadata"}
ALGORITHM = {"id": "borda-por-tons", "version": "1.1.0"}
SIDES = ("top", "bottom", "left", "right")
Classes = NDArray[np.uint8]


class MaskRefused(GeoreferencingError):
    """A photo whose mask leaves too little terrain: the mask is never used."""


def tone_limits(gray: NDArray[np.uint8], profile: MaskProfile) -> tuple[float, float]:
    """The darkest and the lightest tone still terrain, from the core of the photo."""
    rows, cols = gray.shape
    dr, dc = int(rows * (1 - profile.core_ratio) / 2), int(cols * (1 - profile.core_ratio) / 2)
    core = gray[dr : rows - dr, dc : cols - dc].astype(float)
    dark = float(np.quantile(core, profile.dark_quantile))
    light = float(np.quantile(core, profile.light_quantile))
    return dark * profile.dark_ratio, 255.0 - (255.0 - light) * profile.light_ratio


def depths(classes: Classes, scale: float) -> dict[str, int]:
    """How deep the non-terrain reaches from each side, in photo pixels: the median over
    the lines across that side that meet terrain at all (a scan slightly turned has a
    frame thicker at one end; the median says how thick it is)."""
    terrain = classes == TERRAIN
    found = {}
    for side, view in (
        ("top", terrain),
        ("bottom", terrain[::-1, :]),
        ("left", terrain.T),
        ("right", terrain.T[::-1, :]),
    ):
        lines = view.any(axis=0)
        reach = view.argmax(axis=0)[lines] if lines.any() else np.array([view.shape[0]])
        found[side] = round(float(np.median(reach)) * scale)
    return found


def areas(classes: Classes) -> dict[str, float]:
    total = classes.size
    return {
        name: round(float(np.count_nonzero(classes == int(k))) / total, 6)
        for k, name in CLASSES.items()
    }


def mask_document(
    photo: Mapping[str, Any],
    profile: MaskProfile,
    limits: tuple[float, float],
    classes: Classes,
    scale: float,
    raster: Mapping[str, str],
) -> dict[str, Any]:
    """`photo`: sha256, width, height; `classes`: at the analysis scale (`scale` photo
    pixels per analysis pixel); `raster`: name and SHA-256 of the full-size class file."""
    share = areas(classes)
    if share["terrain"] < profile.min_terrain_ratio:
        raise MaskRefused(
            f"a máscara deixaria só {share['terrain']:.0%} de terreno "
            f"(o perfil exige {profile.min_terrain_ratio:.0%})"
        )
    return {
        "schema_version": MASK_SCHEMA_VERSION,
        "photo": {
            "sha256": photo["sha256"],
            "width": photo["width"],
            "height": photo["height"],
            "pixel_space": "target_pixel_corner_origin",
        },
        "profile": profile.reference(),
        "algorithm": dict(ALGORITHM),
        "classes": dict(CLASSES),
        "tones": {"dark_limit": round(limits[0], 3), "light_limit": round(limits[1], 3)},
        "border_px": depths(classes, scale),
        "areas": share,
        "raster": dict(raster),
        "parent_sha256": None,
        "corrections": [],
    }
