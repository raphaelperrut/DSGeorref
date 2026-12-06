"""Versioned, stratified scientific corpus (EPIC-021, ADR-053)."""

from .invariants import validate, violations
from .manifest import canonical, digest, parse
from .records import CorpusError, Manifest
from .report import report

__all__ = [
    "CorpusError",
    "Manifest",
    "canonical",
    "digest",
    "parse",
    "report",
    "validate",
    "violations",
]
