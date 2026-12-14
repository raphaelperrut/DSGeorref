"""Provisional spatial components (EPIC-054, ADR-064, REQ-DIS-001, BC-005): clues from
several sources, a versioned score, components a person can correct, and never proof of
overlap or acceptance: nothing here becomes an edge of the reference graph (ADR-063)."""

from .document import (
    COMPONENTS_VERSION,
    ProvisionalComponents,
    components_document,
    parse_components,
)
from .errors import ComponentsError
from .grouping import Group, group, joined
from .model import CORRECTIONS, SOURCES, Clue, Correction, Link, Photo
from .profile import PROFILE_VERSION, ComponentsProfile, parse_profile

__all__ = [
    "COMPONENTS_VERSION",
    "CORRECTIONS",
    "PROFILE_VERSION",
    "SOURCES",
    "Clue",
    "ComponentsError",
    "ComponentsProfile",
    "Correction",
    "Group",
    "Link",
    "Photo",
    "ProvisionalComponents",
    "components_document",
    "group",
    "joined",
    "parse_components",
    "parse_profile",
]
