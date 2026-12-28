"""EPIC-058 Lote 4: one contract for every provider (the static catalog, the STAC API and
the local mirror) and the egress modes end to end (REQ-SRC-003, REQ-OFF-001, ADR-047,
ADR-052)."""

import json
import re
import socket
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import Handler
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Refused
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.audit import AuditLog
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import (
    ElevationReader,
    MirrorProvider,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.gateway import (
    CatalogProvider,
    SourceGateway,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.mirror_commands import (
    source_index_file,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.stac import StacProvider
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from test_local_mirror import AREA as MIRROR_AREA
from test_local_mirror import CAPS as ELEVATION_CAPS
from test_local_mirror import _tile
from test_stac import AREA, HOST, INPE, ITEMS, resolver, serve

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
PURCHASE = re.compile(r"buy|purchase|order|pay|bill|checkout|cart", re.IGNORECASE)
WHEN = "2025-07-01/2025-07-31"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def policy(mode: str, providers: list[str]) -> src.EgressPolicy:
    document = _load(INPE / "egress-policy.json")
    document |= {"mode": mode, "allowed_providers": providers, "trusted_networks": ["127.0.0.0/8"]}
    return src.parse_policy(document)


def catalog(mirror: str) -> CatalogProvider:
    port = mirror.rsplit(":", 1)[1]
    document = _load(CONTRACT / "examples/static-catalog.example.json")
    document["capabilities"]["capabilities"]["download"]["hosts"] = [HOST]
    for offer in document["offers"]:
        offer["url"] = f"http://{HOST}:{port}/ok.tif"
    return CatalogProvider(src.parse_catalog(document))


def stac(mirror: str, tmp_path: Path, mode: str, audit: AuditLog | None = None) -> StacProvider:
    base = serve(mirror)
    document = _load(INPE / "stac-provider.json")
    for capability in ("search", "metadata", "download"):
        document["capabilities"]["capabilities"][capability] = {"hosts": [HOST]}
    config = replace(src.parse_stac_config(document), api_root=f"{base}/bdc/stac/v1", clouds=None)
    return StacProvider(config, policy(mode, ["inpe-bdc"]), tmp_path, resolver, audit)


def local_mirror(tmp_path: Path) -> Path:
    folder = tmp_path / "espelho"
    folder.mkdir()
    _tile(folder / "s14w048.tif", -48.0, -13.0)
    _tile(folder / "s14w049.tif", -49.0, -13.0)
    capabilities = tmp_path / "caps.json"
    capabilities.write_text(json.dumps(ELEVATION_CAPS), encoding="utf-8")
    assert source_index_file(folder, capabilities, "mdt-1-arcsec")[1] == 0
    return folder / "dsgeorref-mirror.json"


def providers(mirror: str, tmp_path: Path) -> dict[str, Any]:
    reader = ElevationReader(local_mirror(tmp_path))
    return {
        "catalog": catalog(mirror),
        "stac": stac(mirror, tmp_path, "restricted"),
        "mirror": MirrorProvider(reader.mirror),
    }


@pytest.mark.parametrize("kind", ["catalog", "stac", "mirror"])
def test_provider_capability_contract_allowlist_ssrf_no_purchase(
    mirror: str, tmp_path: Path, kind: str
) -> None:
    """REQ-SRC-003: every provider, whatever its kind, offers only search, metadata and
    download, each limited to the hosts it declares; has no way to buy, order or pay;
    never offers for acquisition an asset class without a licence or a rights record; and
    none of its offers reaches a host it did not declare or an internal address."""
    provider = providers(mirror, tmp_path)[kind]
    capabilities = provider.capabilities()
    assert set(capabilities.hosts) == {"search", "metadata", "download"}
    assert not [name for name in dir(provider) if PURCHASE.search(name)]
    assert not [s for s in src.STATES if PURCHASE.search(s)]
    restricted = policy("restricted", [capabilities.provider_id])
    if kind == "stac":
        provider.search(AREA, WHEN)
    offers = provider.offers()
    assert offers or kind == "mirror"  # a mirror's data is already held: nothing to fetch
    for offer in offers:
        state = src.decide(offer, capabilities, restricted).state
        asset_class = capabilities.classes[offer.class_id]
        if asset_class.license_id is None or asset_class.rights is None:
            assert state != "available"
        if state != "available":
            continue
        for url in ("https://fora.exemplo.org/a.tif", "https://169.254.169.254/latest"):
            outside = replace(offer, url=url)
            assert src.decide(outside, capabilities, restricted).state == "host_not_allowed"
    assert not offers or any(src.decide(o, capabilities, restricted).downloadable for o in offers)


def test_offline_zero_egress_restricted_allowlist_connected_audit(
    mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-OFF-001: offline (the default) opens no connection and resolves no name for any
    provider, while the local mirror still answers; restricted reaches only the hosts a
    provider declares (a next page elsewhere is refused); connected requires an audit
    log, and every request decided, done or refused, is appended to it, URLs redacted."""
    catalog_provider = catalog(mirror)
    offer = next(iter(catalog_provider.catalog.offers.values()))
    mirror_path = local_mirror(tmp_path)
    offline_stac = stac(mirror, tmp_path, "offline")

    attempts: list[str] = []

    def refuse(*args: Any, **kwargs: Any) -> Any:
        attempts.append(repr(args[:1]))
        raise OSError("rede proibida")

    def resolver_refuses(host: str, port: int) -> list[str]:
        attempts.append(host)
        raise OSError("rede proibida")

    with monkeypatch.context() as patch:
        patch.setattr(socket, "create_connection", refuse)
        patch.setattr(socket, "getaddrinfo", refuse)
        offline = src.parse_policy(_load(CONTRACT / "examples/egress-policy.example.json"))
        gateway = SourceGateway(
            offline, [catalog_provider], tmp_path, src.Budget(1, 10**9), resolver_refuses
        )
        with pytest.raises(Refused) as blocked:
            gateway.download(offer)
        assert blocked.value.code == "offline_blocked"
        offline_stac.resolver = resolver_refuses
        with pytest.raises(Refused) as searched:
            offline_stac.search(AREA, WHEN)
        assert searched.value.code == "offline_blocked"
        window = ElevationReader(mirror_path).window(MIRROR_AREA, "EPSG:32723")
        assert window.coverage == 1.0
    assert attempts == []

    restricted = stac(mirror, tmp_path, "restricted")
    page = json.loads(Handler.routes[ITEMS][2])
    page["links"] = [{"rel": "next", "href": "http://outro.local/bdc/stac/v1/pagina-2"}]
    Handler.routes[ITEMS] = (
        200,
        {"Content-Type": "application/geo+json"},
        json.dumps(page).encode(),
    )
    with pytest.raises(Refused) as elsewhere:
        restricted.search(AREA, WHEN)
    assert elsewhere.value.code == "host_not_allowed"

    connected = policy("connected", ["catalogo-exemplo", "inpe-bdc"])
    with pytest.raises(src.SourceError, match="auditoria"):
        SourceGateway(connected, [catalog_provider], tmp_path, src.Budget(1, 10**9))
    with pytest.raises(src.SourceError, match="auditoria"):
        stac(mirror, tmp_path, "connected")
    log = AuditLog(tmp_path / "auditoria.jsonl")
    audited = SourceGateway(
        connected, [catalog_provider], tmp_path, src.Budget(1, 10**9), resolver, log
    )
    audited.download(replace(offer, url=offer.url + "?token=segredo"))
    with pytest.raises(Refused):
        audited.download(offer)  # the budget is spent: refused, and still audited
    stac(mirror, tmp_path, "connected", log).search(AREA, WHEN)
    lines = [json.loads(line) for line in log.path.read_text("utf-8").splitlines()]
    assert [(e["action"], e["outcome"]) for e in lines] == [
        ("download", "done"),
        ("download", "budget_exhausted"),
        ("search", "done"),
        ("search", "done"),
    ]
    assert all(e["mode"] == "connected" and e["policy"] for e in lines)
    assert "segredo" not in log.path.read_text("utf-8") and lines[0]["sha256"]
