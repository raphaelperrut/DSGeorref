"""Matches and projective homography of a target-reference pair (EPIC-023, ADR-044/045)."""

from .candidate import (
    CANDIDATE_SCHEMA_VERSION,
    ESTIMATION_VERSION,
    FAILURES,
    MATCHER_VERSION,
    HomographyCandidate,
    Inlier,
    Level,
    WindowOrigin,
    candidate_document,
    parse_candidate,
)
from .errors import ExternalMatcherFailed, GeoreferencingError
from .estimator import IMPLEMENTATIONS, EstimatorUse, Implementation, estimator_use
from .matcher import MatcherUse, matcher_use_document, parse_matcher_use
from .profile import PROFILE_SCHEMA_VERSION, MatchingProfile, parse_profile, profile_digest
from .runner import CLASSIC_RUNNER_ID, CLASSIC_RUNNER_VERSION, classic_runner
from .seeds import derive_seed
from .spaces import Homography, MapFrame

__all__ = [
    "CANDIDATE_SCHEMA_VERSION",
    "CLASSIC_RUNNER_ID",
    "CLASSIC_RUNNER_VERSION",
    "ESTIMATION_VERSION",
    "FAILURES",
    "IMPLEMENTATIONS",
    "MATCHER_VERSION",
    "PROFILE_SCHEMA_VERSION",
    "EstimatorUse",
    "ExternalMatcherFailed",
    "GeoreferencingError",
    "Homography",
    "HomographyCandidate",
    "Implementation",
    "Inlier",
    "Level",
    "MapFrame",
    "MatcherUse",
    "MatchingProfile",
    "WindowOrigin",
    "candidate_document",
    "classic_runner",
    "derive_seed",
    "estimator_use",
    "matcher_use_document",
    "parse_candidate",
    "parse_matcher_use",
    "parse_profile",
    "profile_digest",
]
