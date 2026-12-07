"""The versioned failure taxonomy of BC-012 (EPIC-030)."""

from .model import (
    ACTIONS,
    CATEGORIES,
    RETRYABILITY,
    STAGES,
    TAXONOMY_SCHEMA_VERSION,
    Entry,
    Taxonomy,
    TaxonomyError,
    parse_taxonomy,
    taxonomy_violations,
    version_violations,
)

__all__ = [
    "ACTIONS",
    "CATEGORIES",
    "RETRYABILITY",
    "STAGES",
    "TAXONOMY_SCHEMA_VERSION",
    "Entry",
    "Taxonomy",
    "TaxonomyError",
    "parse_taxonomy",
    "taxonomy_violations",
    "version_violations",
]
