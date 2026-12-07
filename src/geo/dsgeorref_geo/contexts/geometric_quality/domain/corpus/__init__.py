"""Versioned, stratified scientific corpus (EPIC-021, ADR-053)."""

from .baseline import BASELINE_SCHEMA_VERSION, baseline
from .invariants import validate, violations
from .manifest import canonical, digest, parse
from .promotion import PROMOTE, REJECT, Evidence, decide
from .promotion_records import BenchmarkResult, PromotionProfile, parse_profile, parse_result
from .records import CorpusError, Manifest
from .report import report
from .sentinels import SentinelSet, parse_sentinels, sentinel_violations

__all__ = [
    "BASELINE_SCHEMA_VERSION",
    "PROMOTE",
    "REJECT",
    "BenchmarkResult",
    "CorpusError",
    "Evidence",
    "Manifest",
    "PromotionProfile",
    "SentinelSet",
    "baseline",
    "canonical",
    "decide",
    "digest",
    "parse",
    "parse_profile",
    "parse_result",
    "parse_sentinels",
    "report",
    "sentinel_violations",
    "validate",
    "violations",
]
