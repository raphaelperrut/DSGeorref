"""Matches and projective homography of a target-reference pair (EPIC-023, ADR-044/045)."""

from .candidate import (
    CANDIDATE_SCHEMA_VERSION,
    FAILURES,
    HomographyCandidate,
    candidate_document,
    parse_candidate,
)
from .errors import GeoreferencingError
from .profile import PROFILE_SCHEMA_VERSION, MatchingProfile, parse_profile, profile_digest
from .seeds import derive_seed
from .spaces import Homography, MapFrame

__all__ = [
    "CANDIDATE_SCHEMA_VERSION",
    "FAILURES",
    "PROFILE_SCHEMA_VERSION",
    "GeoreferencingError",
    "Homography",
    "HomographyCandidate",
    "MapFrame",
    "MatchingProfile",
    "candidate_document",
    "derive_seed",
    "parse_candidate",
    "parse_profile",
    "profile_digest",
]
