"""The search profile (EPIC-022 Lote 1): every parameter of the probable search, hashed.

The coarse localization embeds a BC-006 matching-profile document, applied at the coarse
working GSD; BC-005 keeps it as published data (checked by BC-006 when used), never as a
shared model. 1.1.0 adds `max_scale_ratio`: a coarse localization whose projected
footprint is more than that factor larger or smaller (linearly) than the estimated one is
discarded.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SearchError
from .fields import ID, digest, field, integer, number, positive, text

PROFILE_SCHEMA_VERSION = "1.1.0"


@dataclass(frozen=True)
class SearchProfile:
    profile_id: str
    profile_version: str
    provisional: bool
    matching_profile: Mapping[str, Any]  # matching-profile 1.0.0 document (BC-006)
    min_inliers: int
    max_scale_ratio: float
    footprint_factor: float
    min_size_m: float
    overlap_ratio: float
    max_windows: int
    max_seconds: float
    sha256: str


def parse_search_profile(document: Any) -> SearchProfile:
    w = "perfil de busca"
    if field(document, "schema_version", str, w) != PROFILE_SCHEMA_VERSION:
        raise SearchError(f"{w}: schema_version deve ser {PROFILE_SCHEMA_VERSION}")
    localization = field(document, "localization", Mapping, w)
    window, grid = field(document, "window", Mapping, w), field(document, "grid", Mapping, w)
    budget = field(document, "budget", Mapping, w)
    overlap = number(grid, "overlap_ratio", w, 0.0, 0.9)
    if overlap >= 0.9:
        raise SearchError(f"{w}: overlap_ratio deve ser menor que 0,9")
    return SearchProfile(
        profile_id=text(document, "profile_id", w, ID),
        profile_version=text(document, "profile_version", w),
        provisional=field(document, "provisional", bool, w),
        matching_profile=dict(field(localization, "matching_profile", Mapping, w)),
        min_inliers=integer(localization, "min_inliers", w, 4),
        max_scale_ratio=number(localization, "max_scale_ratio", w, 1.0),
        footprint_factor=number(window, "footprint_factor", w, 1.0),
        min_size_m=positive(window, "min_size_m", w),
        overlap_ratio=overlap,
        max_windows=integer(budget, "max_windows_per_target", w, 1),
        max_seconds=positive(budget, "max_seconds_per_target", w),
        sha256=digest(document),
    )
