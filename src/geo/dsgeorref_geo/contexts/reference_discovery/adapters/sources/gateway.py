"""The source gateway by capabilities (EPIC-027 Lote 3, REQ-SRC-001, REQ-SRC-002, ADR-047).

Every provider reaches the network only through here. A provider states its capabilities
and its offers; it has no way to buy, order or pay (D3). For each download the gateway:
1. decides the offer's availability under the egress policy (Lote 1) and refuses, with
   that state, anything but `available`, before any name is resolved;
2. refuses when the run's budget (downloads and bytes) is spent;
3. fetches with the safe fetcher (Lote 2), limited to the provider's download hosts, to
   the smaller of the policy's byte limit and what the budget has left, and to the SHA-256
   the offer declares; a large file of known size comes in pieces (pieces.py);
4. for a GeoTIFF whose provider declares a CRS or says which it accepts (EPIC-058 Lote 3,
   REQ-CRS-007), reads the CRS of the file it got: missing, ambiguous, not the declared
   one, implausible or not accepted is `crs_blocked`, and the file is removed;
5. charges the budget and returns the record, with the audit trail and the rights record
   of the offer's asset class (EPIC-058, REQ-PUB-003), which goes on with the asset.
With an `AuditLog` (EPIC-058 Lote 4, REQ-OFF-001), every download decided, done or
refused, is also appended to that file; the connected mode requires one.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from rasterio.errors import RasterioError

from ...domain.sources import (
    Availability,
    Budget,
    EgressPolicy,
    Offer,
    ProviderCapabilities,
    StaticCatalog,
    decide,
)
from ..crs import assess, raster_crs
from .addresses import NoPieces, Refused
from .audit import AuditLog, require_audit
from .fetching import Progress, Resolver, fetch, system_resolver
from .pieces import LARGE, Pace, fetch_in_pieces


class Provider(Protocol):
    """What a provider gives the gateway. There is no purchase or order method."""

    def capabilities(self) -> ProviderCapabilities: ...

    def offers(self) -> list[Offer]: ...


@dataclass(frozen=True)
class CatalogProvider:
    """A provider described by a static catalog file (tests, local mirror)."""

    catalog: StaticCatalog

    def capabilities(self) -> ProviderCapabilities:
        return self.catalog.capabilities

    def offers(self) -> list[Offer]:
        return list(self.catalog.offers.values())


@dataclass
class Download:
    offer: Offer
    sha256: str
    size: int
    path: Path
    audit: list[dict[str, Any]] = field(default_factory=list)
    rights: dict[str, Any] = field(default_factory=dict)  # licence, attribution, terms


class SourceGateway:
    def __init__(
        self,
        policy: EgressPolicy,
        providers: Iterable[Provider],
        quarantine: Path,
        budget: Budget,
        resolver: Resolver = system_resolver,
        audit: AuditLog | None = None,
        progress: Callable[[Offer], Progress] | None = None,
    ) -> None:
        """`progress` makes the callback that follows one download (EPIC-058 Lote 4)."""
        require_audit(policy, audit)
        self.progress = progress
        self.policy, self.quarantine, self.budget, self.resolver = (
            policy,
            quarantine,
            budget,
            resolver,
        )
        self.audit = audit
        self.providers = {p.capabilities().provider_id: p for p in providers}

    def availability(self, offer: Offer) -> Availability:
        provider = self.providers.get(offer.provider_id)
        if provider is None:
            return Availability(
                "provider_not_allowed", f"provider {offer.provider_id} desconhecido"
            )
        return decide(offer, provider.capabilities(), self.policy)

    def offers(self) -> list[tuple[Offer, Availability]]:
        return [(o, self.availability(o)) for p in self.providers.values() for o in p.offers()]

    def download(self, offer: Offer, pace: Pace | None = None) -> Download:
        try:
            download = self._download(offer, pace)
        except Refused as refused:
            self._log(offer, refused.code)
            raise
        self._log(offer, "done", sha256=download.sha256, bytes=download.size)
        return download

    def _log(self, offer: Offer, outcome: str, **extra: Any) -> None:
        if self.audit is not None:
            self.audit.record(
                self.policy,
                provider=offer.provider_id,
                action="download",
                asset=offer.asset_id,
                url=offer.url,
                outcome=outcome,
                **extra,
            )

    def _download(self, offer: Offer, pace: Pace | None) -> Download:
        verdict = self.availability(offer)
        if not verdict.downloadable:
            raise Refused(verdict.state, verdict.reason)
        if self.budget.downloads < 1 or self.budget.bytes < 1:
            raise Refused("budget_exhausted", "orçamento de downloads ou de bytes esgotado")
        limit = min(self.policy.limits.max_bytes, self.budget.bytes)
        policy = replace(self.policy, limits=replace(self.policy.limits, max_bytes=limit))
        hosts = self.providers[offer.provider_id].capabilities().hosts["download"]
        options: dict[str, Any] = {
            "resolver": self.resolver,
            "expected_sha256": offer.sha256,
            "progress": None if self.progress is None else self.progress(offer),
        }
        size = offer.size_bytes or 0
        try:
            if not LARGE <= size <= limit:
                raise NoPieces("http_error", "pequeno, ou de tamanho desconhecido")
            result = fetch_in_pieces(
                offer.url, policy, hosts, self.quarantine, size, pace=pace, **options
            )
        except NoPieces:
            result = fetch(offer.url, policy, hosts, self.quarantine, **options)
        self._check_crs(offer, result)
        self.budget.spend(result.size)
        asset_class = self.providers[offer.provider_id].capabilities().classes[offer.class_id]
        rights = asset_class.rights.document() if asset_class.rights else {}
        rights |= {"license": asset_class.license_id, "redistribution": asset_class.redistribution}
        return Download(offer, result.sha256, result.size, result.path, result.audit, rights)

    def _check_crs(self, offer: Offer, result: Any) -> None:
        """REQ-CRS-007: the CRS a provider returns is the one it declared and one it is
        accepted for; anything else leaves nothing behind."""
        accepts = getattr(self.providers[offer.provider_id], "accepts_crs", None)
        if offer.media_type != "image/tiff" or (offer.crs is None and accepts is None):
            return
        try:
            crs, bounds = raster_crs(result.path)
        except (RasterioError, OSError):
            crs, bounds = None, (0.0, 0.0, 0.0, 0.0)
        verdict = assess(crs, bounds, "EPSG:4326", declared=offer.crs)
        problem = None if verdict.usable else verdict.reason
        if problem is None and accepts is not None and not accepts(verdict.source):
            problem = f"CRS {verdict.source} não é aceito deste provider"
        if problem is None:
            result.audit.append({"event": "crs_checked", "crs": verdict.source})
            return
        if not result.reused:  # identical bytes already there belong to an earlier download
            result.path.unlink(missing_ok=True)
        refused = Refused("crs_blocked", problem)
        refused.audit = [*result.audit, {"event": "crs_blocked", "reason": problem}]
        raise refused
