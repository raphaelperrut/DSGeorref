"""A static catalog: a provider described by a file (EPIC-027 Lote 3, ADR-047, D6).

`static-catalog.schema.json` 1.0.0 holds a provider's capabilities (the same contract as
any provider) and the offers it makes, each with its asset class, URL, media type and,
when known, size and SHA-256. It serves the tests and a local mirror, and is the simplest
provider the gateway accepts: it searches nothing on the network.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .availability import Offer
from .capabilities import ProviderCapabilities, parse_capabilities
from .errors import SourceError
from .policy import ID, MEDIA, keys

CATALOG_VERSION = "1.0.0"
OFFER_KEYS = ("asset_id", "class_id", "url", "media_type", "size_bytes", "sha256")
HEX64 = re.compile(r"^[a-f0-9]{64}$")


@dataclass(frozen=True)
class StaticCatalog:
    capabilities: ProviderCapabilities
    offers: Mapping[str, Offer]  # by asset id


def _offer(record: Any, provider_id: str, where: str) -> Offer:
    o = keys(record, OFFER_KEYS, where)
    size, sha = o["size_bytes"], o["sha256"]
    checks = (
        isinstance(o["asset_id"], str) and bool(o["asset_id"].strip()),
        isinstance(o["class_id"], str) and bool(ID.match(o["class_id"])),
        isinstance(o["url"], str) and bool(o["url"]),
        isinstance(o["media_type"], str) and bool(MEDIA.match(o["media_type"])),
        size is None or (isinstance(size, int) and not isinstance(size, bool) and size > 0),
        sha is None or (isinstance(sha, str) and bool(HEX64.match(sha))),
    )
    if not all(checks):
        raise SourceError(f"{where}: oferta malformada")
    return Offer(provider_id, o["class_id"], o["asset_id"], o["url"], o["media_type"], size, sha)


def parse_catalog(document: Any) -> StaticCatalog:
    w = "catálogo estático"
    top = keys(document, ("schema_version", "capabilities", "offers"), w)
    if top["schema_version"] != CATALOG_VERSION:
        raise SourceError(f"{w}: schema_version deve ser {CATALOG_VERSION}")
    capabilities = parse_capabilities(top["capabilities"])
    if not isinstance(top["offers"], list):
        raise SourceError(f"{w}: offers deve ser uma lista")
    offers = [_offer(o, capabilities.provider_id, f"{w}.offers") for o in top["offers"]]
    if len({o.asset_id for o in offers}) != len(offers):
        raise SourceError(f"{w}: asset_id repetido")
    return StaticCatalog(capabilities, {o.asset_id: o for o in offers})
