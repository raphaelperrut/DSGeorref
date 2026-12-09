"""The marginal metadata of a photo: what its margins say (EPIC-048, REQ-MTD-001)."""

from .document import (
    METADATA_SCHEMA_VERSION,
    STATUSES,
    Entry,
    MarginalMetadata,
    entry,
    metadata_document,
    method,
    parse_metadata,
)
from .normalizing import FIELDS, Unreadable, check_value, normalize
from .regions import (
    REGIONS_SCHEMA_VERSION,
    RegionSettings,
    orientation,
    reading_order,
    regions_document,
    side_of,
)

__all__ = [
    "FIELDS",
    "METADATA_SCHEMA_VERSION",
    "REGIONS_SCHEMA_VERSION",
    "STATUSES",
    "Entry",
    "MarginalMetadata",
    "RegionSettings",
    "Unreadable",
    "check_value",
    "entry",
    "metadata_document",
    "method",
    "normalize",
    "orientation",
    "parse_metadata",
    "reading_order",
    "regions_document",
    "side_of",
]
