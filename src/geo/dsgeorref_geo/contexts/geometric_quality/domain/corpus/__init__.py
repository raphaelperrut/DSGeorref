"""Versioned, stratified scientific corpus (EPIC-021, ADR-053)."""

from .invariants import validate, violations
from .manifest import canonical, digest, parse
from .promotion import PROMOTE, REJECT, decide
from .promotion_records import BenchmarkResult, PromotionProfile, parse_profile, parse_result
from .records import CorpusError, Manifest
from .report import report

__all__ = [
    "PROMOTE",
    "REJECT",
    "BenchmarkResult",
    "CorpusError",
    "Manifest",
    "PromotionProfile",
    "canonical",
    "decide",
    "digest",
    "parse",
    "parse_profile",
    "parse_result",
    "report",
    "validate",
    "violations",
]
