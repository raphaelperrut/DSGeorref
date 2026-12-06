"""Strong Geometric Verifier (EPIC-024, ADR-046, BC-007): catalog, profile and verdict."""

from .catalog import (
    FAILURE_CLASSES,
    HARD_GATES,
    NOT_APPLICABLE,
    REVIEW_GATES,
    VERDICTS,
    VERIFIER_VERSION,
    Metric,
)
from .decide import verify
from .intake import evidence_of
from .profile import PROFILE_SCHEMA_VERSION, SgvError, SgvProfile, digest, parse_sgv_profile
from .reading import parse_verdict
from .verdict import (
    VERDICT_SCHEMA_VERSION,
    HardGate,
    ReviewGate,
    Verdict,
    failure_class_of,
    outcome,
    verdict_document,
    verdict_of,
)

__all__ = [
    "FAILURE_CLASSES",
    "HARD_GATES",
    "NOT_APPLICABLE",
    "PROFILE_SCHEMA_VERSION",
    "REVIEW_GATES",
    "VERDICTS",
    "VERDICT_SCHEMA_VERSION",
    "VERIFIER_VERSION",
    "HardGate",
    "Metric",
    "ReviewGate",
    "SgvError",
    "SgvProfile",
    "Verdict",
    "digest",
    "evidence_of",
    "failure_class_of",
    "outcome",
    "parse_sgv_profile",
    "parse_verdict",
    "verdict_document",
    "verdict_of",
    "verify",
]
