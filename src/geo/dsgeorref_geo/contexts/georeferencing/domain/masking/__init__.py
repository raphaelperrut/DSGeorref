"""The analysis mask of a photo, its profile and its corrections (EPIC-045, ADR-042)."""

from .correction import (
    CORRECTION_SCHEMA_VERSION,
    Correction,
    Polygon,
    corrected_document,
    parse_correction,
)
from .model import (
    ALGORITHM,
    CLASSES,
    EMPTY,
    MASK_SCHEMA_VERSION,
    METADATA,
    TERRAIN,
    MaskRefused,
    areas,
    depths,
    mask_document,
    tone_limits,
)
from .profile import MASK_PROFILE_SCHEMA_VERSION, MaskProfile, parse_mask_profile

__all__ = [
    "ALGORITHM",
    "CLASSES",
    "CORRECTION_SCHEMA_VERSION",
    "EMPTY",
    "MASK_PROFILE_SCHEMA_VERSION",
    "MASK_SCHEMA_VERSION",
    "METADATA",
    "TERRAIN",
    "Correction",
    "MaskProfile",
    "MaskRefused",
    "Polygon",
    "areas",
    "corrected_document",
    "depths",
    "mask_document",
    "parse_correction",
    "parse_mask_profile",
    "tone_limits",
]
