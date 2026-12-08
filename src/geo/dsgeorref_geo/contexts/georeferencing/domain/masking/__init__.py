"""The analysis mask of a photo and its profile (EPIC-045, ADR-042)."""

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
    "EMPTY",
    "MASK_PROFILE_SCHEMA_VERSION",
    "MASK_SCHEMA_VERSION",
    "METADATA",
    "TERRAIN",
    "MaskProfile",
    "MaskRefused",
    "areas",
    "depths",
    "mask_document",
    "parse_mask_profile",
    "tone_limits",
]
