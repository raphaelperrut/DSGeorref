"""Strong Geometric Verifier (EPIC-024, EPIC-025, ADR-046, BC-007): catalog, QualityProfile
(lineage, calibration, clones) and verdict."""

from .calibration import (
    REPORT_SCHEMA_VERSION,
    Sample,
    calibration_report,
    check_report,
    thresholds,
)
from .catalog import (
    FAILURE_CLASSES,
    HARD_GATES,
    NOT_APPLICABLE,
    REVIEW_GATES,
    VERDICTS,
    VERIFIER_VERSION,
    Metric,
)
from .cloning import clone_violations
from .decide import verify
from .errors import SgvError
from .intake import evidence_of
from .lineage import Calibration, Lineage
from .profile import PROFILE_SCHEMA_VERSION, SgvProfile, digest, parse_sgv_profile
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
    "REPORT_SCHEMA_VERSION",
    "REVIEW_GATES",
    "VERDICTS",
    "VERDICT_SCHEMA_VERSION",
    "VERIFIER_VERSION",
    "Calibration",
    "HardGate",
    "Lineage",
    "Metric",
    "ReviewGate",
    "Sample",
    "SgvError",
    "SgvProfile",
    "Verdict",
    "calibration_report",
    "check_report",
    "clone_violations",
    "digest",
    "evidence_of",
    "failure_class_of",
    "outcome",
    "parse_sgv_profile",
    "parse_verdict",
    "thresholds",
    "verdict_document",
    "verdict_of",
    "verify",
]
