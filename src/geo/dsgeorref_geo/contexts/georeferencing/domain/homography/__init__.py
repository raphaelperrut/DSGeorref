"""Matches and projective homography of a target-reference pair (EPIC-023, ADR-044/045)."""

from .candidate import (
    CANDIDATE_SCHEMA_VERSION,
    FAILURES,
    HomographyCandidate,
    Inlier,
    Level,
    WindowOrigin,
    candidate_document,
    parse_candidate,
)
from .errors import GeoreferencingError
from .profile import PROFILE_SCHEMA_VERSION, MatchingProfile, parse_profile, profile_digest
from .runner import CLASSIC_RUNNER_ID, CLASSIC_RUNNER_VERSION, classic_runner
from .seeds import derive_seed
from .spaces import Homography, MapFrame

__all__ = [
    "CANDIDATE_SCHEMA_VERSION",
    "CLASSIC_RUNNER_ID",
    "CLASSIC_RUNNER_VERSION",
    "FAILURES",
    "PROFILE_SCHEMA_VERSION",
    "GeoreferencingError",
    "Homography",
    "HomographyCandidate",
    "Inlier",
    "Level",
    "MapFrame",
    "MatchingProfile",
    "WindowOrigin",
    "candidate_document",
    "classic_runner",
    "derive_seed",
    "parse_candidate",
    "parse_profile",
    "profile_digest",
]
