"""The marginal metadata of a photo: what its margins say (EPIC-048, REQ-MTD-001)."""

from .capture import NothingReviewed, capture_from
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
from .recognizing import MIN_CONFIDENCE, Line, Proposal, recognize
from .regions import (
    REGIONS_SCHEMA_VERSION,
    RegionSettings,
    orientation,
    reading_order,
    regions_document,
    side_of,
)
from .review import REVIEW_SCHEMA_VERSION, Review, ReviewRefused, apply_review, parse_review

__all__ = [
    "FIELDS",
    "METADATA_SCHEMA_VERSION",
    "MIN_CONFIDENCE",
    "REGIONS_SCHEMA_VERSION",
    "REVIEW_SCHEMA_VERSION",
    "STATUSES",
    "Entry",
    "Line",
    "MarginalMetadata",
    "NothingReviewed",
    "Proposal",
    "RegionSettings",
    "Review",
    "ReviewRefused",
    "Unreadable",
    "apply_review",
    "capture_from",
    "check_value",
    "entry",
    "metadata_document",
    "method",
    "normalize",
    "orientation",
    "parse_metadata",
    "parse_review",
    "reading_order",
    "recognize",
    "regions_document",
    "side_of",
]
