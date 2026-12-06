"""QualityProfile registry and lifecycle (EPIC-025 Lote 2, REQ-QUAL-004, ADR-046)."""

from .lifecycle import ACTIVE, CANDIDATE, OFFICIAL, RETIRED, Entry, replay
from .log import EVENTS, KINDS, REGISTRY_SCHEMA_VERSION, Event, Registry, append, parse_registry

__all__ = [
    "ACTIVE",
    "CANDIDATE",
    "EVENTS",
    "KINDS",
    "OFFICIAL",
    "REGISTRY_SCHEMA_VERSION",
    "RETIRED",
    "Entry",
    "Event",
    "Registry",
    "append",
    "parse_registry",
    "replay",
]
