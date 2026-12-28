"""Source gateway of reference providers (EPIC-027, ADR-047, BC-005): egress policy,
provider capabilities (with rights and encoding since EPIC-058) and the availability of
each offer."""

from .availability import STATES, Availability, Offer, decide, held
from .budget import Budget
from .capabilities import CAPABILITIES_VERSION, AssetClass, ProviderCapabilities, parse_capabilities
from .catalog import CATALOG_VERSION, StaticCatalog, parse_catalog
from .clouds import parse_clouds, pass_of
from .errors import SourceError
from .mirror import MIRROR_VERSION, LocalMirror, Tile, parse_mirror
from .policy import POLICY_VERSION, EgressPolicy, Limits, parse_policy
from .rights import DATA_KINDS, Encoding, Rights
from .stac import (
    STAC_VERSION,
    StacConfig,
    StacItem,
    parse_page,
    parse_stac_config,
)

__all__ = [
    "CAPABILITIES_VERSION",
    "CATALOG_VERSION",
    "DATA_KINDS",
    "MIRROR_VERSION",
    "POLICY_VERSION",
    "STAC_VERSION",
    "STATES",
    "AssetClass",
    "Availability",
    "Budget",
    "EgressPolicy",
    "Encoding",
    "Limits",
    "LocalMirror",
    "Offer",
    "ProviderCapabilities",
    "Rights",
    "SourceError",
    "StacConfig",
    "StacItem",
    "StaticCatalog",
    "Tile",
    "decide",
    "held",
    "parse_capabilities",
    "parse_catalog",
    "parse_clouds",
    "parse_mirror",
    "parse_page",
    "parse_policy",
    "parse_stac_config",
    "pass_of",
]
