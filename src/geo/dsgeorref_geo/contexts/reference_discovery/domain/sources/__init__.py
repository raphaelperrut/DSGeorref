"""Source gateway of reference providers (EPIC-027, ADR-047, BC-005): egress policy,
provider capabilities (with rights and encoding since EPIC-058) and the availability of
each offer."""

from .availability import STATES, Availability, Offer, decide
from .budget import Budget
from .capabilities import CAPABILITIES_VERSION, AssetClass, ProviderCapabilities, parse_capabilities
from .catalog import CATALOG_VERSION, StaticCatalog, parse_catalog
from .errors import SourceError
from .policy import POLICY_VERSION, EgressPolicy, Limits, parse_policy
from .rights import DATA_KINDS, Encoding, Rights

__all__ = [
    "CAPABILITIES_VERSION",
    "CATALOG_VERSION",
    "DATA_KINDS",
    "POLICY_VERSION",
    "STATES",
    "AssetClass",
    "Availability",
    "Budget",
    "EgressPolicy",
    "Encoding",
    "Limits",
    "Offer",
    "ProviderCapabilities",
    "Rights",
    "SourceError",
    "StaticCatalog",
    "decide",
    "parse_capabilities",
    "parse_catalog",
    "parse_policy",
]
