"""A STAC API provider for the source gateway (EPIC-058 Lote 3, D4, REQ-CRS-007).

`StacProvider(config, policy, quarantine)` searches one collection with the OGC API
Features query of STAC (`/collections/{id}/items?bbox=&datetime=&limit=`), following the
`next` links up to `max_pages`. Every page is fetched with the gateway's safe fetcher, to
the hosts the provider declares for search, under the egress policy: offline reaches
nothing. The pages are kept only in memory (the part file is removed). `offers()` gives
the offers of the last search to the gateway, which decides and downloads as for any
provider, and `accepts_crs` tells it which CRSs this provider's files may come in. With an
`AuditLog` every page requested is appended to it (EPIC-058 Lote 4); the connected mode
requires one.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ...domain.sources import (
    EgressPolicy,
    Offer,
    ProviderCapabilities,
    StacConfig,
    StacItem,
    parse_page,
)
from .addresses import Refused
from .audit import AuditLog, require_audit
from .fetching import Resolver, fetch, system_resolver


@dataclass
class StacSearch:
    items: list[StacItem]
    skipped: list[str]
    pages: int
    audit: list[dict[str, object]] = field(default_factory=list)


class StacProvider:
    def __init__(
        self,
        config: StacConfig,
        policy: EgressPolicy,
        quarantine: Path,
        resolver: Resolver = system_resolver,
        audit: AuditLog | None = None,
    ) -> None:
        require_audit(policy, audit)
        self.audit = audit
        self.config, self.policy, self.quarantine, self.resolver = (
            config,
            policy,
            quarantine,
            resolver,
        )
        self.found: list[StacItem] = []

    def capabilities(self) -> ProviderCapabilities:
        return self.config.capabilities

    def offers(self) -> list[Offer]:
        return [item.offer for item in self.found]

    def accepts_crs(self, crs: str | None) -> bool:
        return crs in self.config.supported_crs

    def query(self, bbox: tuple[float, float, float, float], datetime: str) -> str:
        """The first page's URL: `bbox` in degrees (west, south, east, north)."""
        query = {
            "bbox": ",".join(f"{v:.6f}" for v in bbox),
            "datetime": datetime,
            "limit": str(self.config.page_limit),
        }
        collection = self.config.collection
        return f"{self.config.api_root}/collections/{collection}/items?{urlencode(query)}"

    def search(self, bbox: tuple[float, float, float, float], datetime: str) -> StacSearch:
        found = StacSearch([], [], 0)
        url: str | None = self.query(bbox, datetime)
        hosts = self.config.capabilities.hosts["search"]
        while url is not None and found.pages < self.config.max_pages:
            result = self._page(url, hosts)
            try:
                page = json.loads(result.path.read_text(encoding="utf-8"))
            finally:
                result.path.unlink(missing_ok=True)
            items, skipped, url = parse_page(page, self.config)
            found.items += items
            found.skipped += skipped
            found.pages += 1
            found.audit += result.audit
        self.found = found.items
        return found

    def _page(self, url: str, hosts: frozenset[str] | None) -> Any:
        try:
            result = fetch(url, self.policy, hosts, self.quarantine, resolver=self.resolver)
        except Refused as refused:
            self._log(url, refused.code)
            raise
        self._log(url, "done", bytes=result.size)
        return result

    def _log(self, url: str, outcome: str, **extra: Any) -> None:
        if self.audit is not None:
            provider = self.config.capabilities.provider_id
            self.audit.record(
                self.policy, provider=provider, action="search", url=url, outcome=outcome, **extra
            )
