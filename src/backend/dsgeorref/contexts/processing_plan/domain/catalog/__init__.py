"""Canonical stages and capabilities of the ProcessingPlan (BC-004, EPIC-029)."""

from .capabilities import (
    CAPABILITY_CATALOG_SCHEMA_VERSION,
    KINDS,
    Budget,
    Capability,
    CapabilityCatalog,
    capability_violations,
    parse_capability,
    parse_capability_catalog,
)
from .fields import PlanError, digest
from .stages import (
    EVIDENCE,
    EXTERNAL,
    PRODUCED,
    RESOURCE_CLASSES,
    STAGE_CATALOG_SCHEMA_VERSION,
    Stage,
    StageCatalog,
    parse_stage_catalog,
    stage_violations,
)

__all__ = [
    "CAPABILITY_CATALOG_SCHEMA_VERSION",
    "EVIDENCE",
    "EXTERNAL",
    "KINDS",
    "PRODUCED",
    "RESOURCE_CLASSES",
    "STAGE_CATALOG_SCHEMA_VERSION",
    "Budget",
    "Capability",
    "CapabilityCatalog",
    "PlanError",
    "Stage",
    "StageCatalog",
    "capability_violations",
    "digest",
    "parse_capability",
    "parse_capability_catalog",
    "parse_stage_catalog",
    "stage_violations",
]
