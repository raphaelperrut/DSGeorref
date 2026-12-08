"""The MaskProfile (EPIC-045 Lotes 1 and 2, ADR-042, REQ-MSK-001/002): how the analysis
mask of a photo is found, versioned and hashed. Nothing is defaulted in code.

- `analysis_px`: the largest side the photo is reduced to for the detection;
- `core_ratio`: the central part of the photo whose tones say what terrain looks like;
- tones: the quantiles of the core (`dark_quantile`, `light_quantile`) and how far below
  and above them a tone stops being terrain. The dark limit is `dark_ratio` x the dark
  quantile; the light limit is 255 - `light_ratio` x (255 - light quantile). A frame of
  1, 2 or 3 is as empty as a frame of 0, and so is a film edge of 252;
- `max_border_ratio`: how deep, from each side, the border may go; a dark lake that
  touches the edge of the photo is never taken for frame beyond it;
- `smoothing_px` (odd) and `safety_px`: the median filter before the tones are judged and
  the band the border is grown by, at the analysis scale, to cover the blurred
  transition between frame and terrain;
- `min_terrain_ratio`: below it the mask is refused, never used;
- metadata (Lote 2): outside the terrain, a mark is a pixel whose tone stands more than
  `contrast` levels away from the median of the `background_px` window around it (a
  white cross on a black frame, a black date on a white film edge), farther than
  `terrain_guard_px` from the terrain (the blurred transition is not a mark), in a group
  of at least `min_area_px` pixels (dust is not a mark), grown by `grow_px` to cover the
  stroke. All at the analysis scale.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import field, integer, number, section
from ..output.profile import canonical_digest

MASK_PROFILE_SCHEMA_VERSION = "1.1.0"
KEYS = (
    "schema_version",
    "profile_id",
    "profile_version",
    "provisional",
    "analysis_px",
    "core_ratio",
    "tones",
    "border",
    "metadata",
)
METADATA_KEYS = {"contrast", "background_px", "terrain_guard_px", "min_area_px", "grow_px"}


@dataclass(frozen=True)
class MaskProfile:
    profile_id: str
    profile_version: str
    provisional: bool
    analysis_px: int
    core_ratio: float
    dark_quantile: float
    light_quantile: float
    dark_ratio: float
    light_ratio: float
    max_border_ratio: float
    smoothing_px: int
    safety_px: int
    min_terrain_ratio: float
    contrast: float
    background_px: int
    terrain_guard_px: int
    min_area_px: int
    grow_px: int
    sha256: str

    def reference(self) -> dict[str, str]:
        return {
            "profile_id": self.profile_id,
            "profile_version": self.profile_version,
            "sha256": self.sha256,
        }


def _odd(record: Mapping[str, Any], key: str, where: str, low: int, high: int) -> int:
    value = integer(record, key, where, low, high)
    if value % 2 == 0:
        raise GeoreferencingError(f"{where}: {key} deve ser ímpar")
    return value


def _metadata(document: Mapping[str, Any], where: str) -> dict[str, Any]:
    record, w = section(document, "metadata", where), f"{where}.metadata"
    if set(record) != METADATA_KEYS:
        names = ", ".join(sorted(METADATA_KEYS))
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {names}")
    return {
        "contrast": number(record, "contrast", w, 0.0, 255.0, open_low=True),
        "background_px": _odd(record, "background_px", w, 3, 255),
        "terrain_guard_px": integer(record, "terrain_guard_px", w, 0, 64),
        "min_area_px": integer(record, "min_area_px", w, 1, 4096),
        "grow_px": integer(record, "grow_px", w, 0, 16),
    }


def parse_mask_profile(document: Any) -> MaskProfile:
    w = "perfil de máscara"
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {', '.join(KEYS)}")
    if document["schema_version"] != MASK_PROFILE_SCHEMA_VERSION:
        raise GeoreferencingError(f"{w}: schema_version deve ser {MASK_PROFILE_SCHEMA_VERSION}")
    tones, border = section(document, "tones", f"{w}"), section(document, "border", f"{w}")
    t, b = f"{w}.tones", f"{w}.border"
    smoothing = _odd(border, "smoothing_px", b, 1, 31)
    if set(tones) != {"dark_quantile", "light_quantile", "dark_ratio", "light_ratio"}:
        raise GeoreferencingError(f"{t}: chaves inesperadas")
    expected = {"max_border_ratio", "smoothing_px", "safety_px", "min_terrain_ratio"}
    if set(border) != expected:
        raise GeoreferencingError(f"{b}: chaves inesperadas")
    return MaskProfile(
        profile_id=field(document, "profile_id", str, w),
        profile_version=field(document, "profile_version", str, w),
        provisional=field(document, "provisional", bool, w),
        analysis_px=integer(document, "analysis_px", w, 256, 4096),
        core_ratio=number(document, "core_ratio", w, 0.1, 0.9),
        dark_quantile=number(tones, "dark_quantile", t, 0.0, 0.2),
        light_quantile=number(tones, "light_quantile", t, 0.8, 1.0),
        dark_ratio=number(tones, "dark_ratio", t, 0.0, 1.0, open_low=True),
        light_ratio=number(tones, "light_ratio", t, 0.0, 1.0, open_low=True),
        max_border_ratio=number(border, "max_border_ratio", b, 0.0, 0.45, open_low=True),
        smoothing_px=smoothing,
        safety_px=integer(border, "safety_px", b, 0, 64),
        min_terrain_ratio=number(border, "min_terrain_ratio", b, 0.0, 1.0, open_low=True),
        **_metadata(document, w),
        sha256=canonical_digest(document),
    )
