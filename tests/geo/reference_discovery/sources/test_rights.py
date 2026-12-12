"""EPIC-058 Lote 1: the rights record, data kind and encoding of each asset class
(provider-capabilities 1.1.0, REQ-PUB-003, D2, D3)."""

import copy
import json
from datetime import date
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.gateway import (
    CatalogProvider,
    SourceGateway,
)
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
HOST = "espelho.local"
BEFORE, AFTER = date(2030, 12, 31), date(2031, 1, 1)  # the examples' valid_until is 2030-12-31


def _load(name: str) -> dict[str, Any]:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


SCHEMA = _load("provider-capabilities.schema.json")
CAPS = _load("examples/provider-capabilities.example.json")
ELEVATION = _load("examples/provider-capabilities-elevacao.example.json")


def policy(*providers: str, **changes: Any) -> src.EgressPolicy:
    document = _load("examples/egress-policy-restricted.example.json")
    document["allowed_providers"] = list(providers)
    return src.parse_policy({**document, **changes})


def offer(provider: str, class_id: str, url: str) -> src.Offer:
    return src.Offer(provider, class_id, "folha", url, "image/tiff", 1000)


def legacy(document: dict[str, Any]) -> dict[str, Any]:
    """The same provider written in 1.0.0: no data kind, rights nor encoding."""
    old = copy.deepcopy(document)
    old["schema_version"] = "1.0.0"
    for asset_class in old["asset_classes"]:
        for key in ("data_kind", "rights", "encoding"):
            del asset_class[key]
    return old


def resolver(host: str, port: int) -> list[str]:
    assert host == HOST, host
    return ["127.0.0.1"]


@pytest.mark.parametrize("document", [CAPS, ELEVATION, legacy(CAPS)])
def test_capability_documents_agree_with_the_schema(document: dict[str, Any]) -> None:
    jsonschema.validate(document, SCHEMA)


def test_provider_policy_manifest_asset_license_record_expiry_attribution_and_fail_closed_acquisition(  # noqa: E501
    mirror: str, tmp_path: Path
) -> None:
    """REQ-PUB-003: every asset class carries a versioned rights record (attribution,
    commercial use, share-alike, cache, transformation, valid until); acquisition fails
    closed when the record is missing or expired, and the downloaded asset leaves the
    gateway with its licence and attribution."""
    provider = src.parse_capabilities(ELEVATION)
    dem = provider.classes["mdt-1-arcsec"]
    assert dem.data_kind == "elevation" and dem.rights is not None and dem.encoding is not None
    assert dem.rights.commercial_use == "forbidden" and dem.rights.share_alike
    assert dem.encoding.physical(81234) == pytest.approx(812.34)  # centimetres, declared
    assert dem.encoding.nodata == -32768 and dem.encoding.vertical_datum == "EGM2008"

    url = "https://mdt.exemplo.org/s14w048.tif"
    allowed = policy("mdt-exemplo")
    on_time = src.decide(offer("mdt-exemplo", "mdt-1-arcsec", url), provider, allowed, BEFORE)
    expired = src.decide(offer("mdt-exemplo", "mdt-1-arcsec", url), provider, allowed, AFTER)
    assert on_time.state == "available" and expired.state == "license_expired_blocked"

    old = src.parse_capabilities(legacy(CAPS))
    assert old.classes["ortho-livre"].rights is None
    unrecorded = src.decide(
        offer("catalogo-exemplo", "ortho-livre", "https://dados.exemplo.org/a.tif"),
        old,
        policy("catalogo-exemplo"),
        BEFORE,
    )
    assert unrecorded.state == "rights_unrecorded_blocked"
    assert {"rights_unrecorded_blocked", "license_expired_blocked"} <= set(src.STATES)

    port = mirror.rsplit(":", 1)[1]
    catalog = _load("examples/static-catalog.example.json")
    catalog["capabilities"]["capabilities"]["download"]["hosts"] = [HOST]
    catalog["offers"][0]["url"] = f"http://{HOST}:{port}/ok.tif"
    parsed = src.parse_catalog(catalog)
    gateway = SourceGateway(
        policy("catalogo-exemplo", trusted_networks=["127.0.0.0/8"]),
        [CatalogProvider(parsed)],
        tmp_path,
        src.Budget(1, 10**9),
        resolver=resolver,
    )
    download = gateway.download(parsed.offers[catalog["offers"][0]["asset_id"]])
    assert download.rights["license"] == "CC-BY-4.0"
    assert download.rights["attribution"] == "Catálogo de exemplo (fictício)"
    assert download.rights["valid_until"] == "2030-12-31"


def _class(document: dict[str, Any], **changes: Any) -> dict[str, Any]:
    broken = copy.deepcopy(document)
    broken["asset_classes"][0].update(changes)
    return broken


def _rights(**changes: Any) -> dict[str, Any]:
    rights = {**ELEVATION["asset_classes"][0]["rights"], **changes}
    return _class(ELEVATION, rights=rights)


def _encoding(**changes: Any) -> dict[str, Any]:
    encoding = {**ELEVATION["asset_classes"][0]["encoding"], **changes}
    return _class(ELEVATION, encoding=encoding)


BROKEN = {
    "no_rights": _class(ELEVATION, rights=None),
    "kind": _class(ELEVATION, data_kind="vector"),
    "imagery_with_encoding": _class(ELEVATION, data_kind="imagery"),
    "elevation_without_encoding": _class(ELEVATION, encoding=None),
    "empty_attribution": _rights(attribution=" "),
    "commercial": _rights(commercial_use="maybe"),
    "share_alike_text": _rights(share_alike="yes"),
    "cache": _rights(cache="unknown"),
    "valid_until_text": _rights(valid_until="sempre"),
    "valid_before_review": _rights(valid_until="2026-01-01"),
    "extra_right": _rights(resale="allowed"),
    "scale_zero": _encoding(scale=0),
    "unit_feet": _encoding(unit="ft"),
    "no_datum": _encoding(vertical_datum=""),
    "rights_in_legacy": {**legacy(CAPS), "asset_classes": CAPS["asset_classes"]},
    "missing_kind_in_modern": {**CAPS, "asset_classes": legacy(CAPS)["asset_classes"]},
}
SCHEMA_BLIND = {"valid_before_review", "empty_attribution", "no_datum"}  # dates, blank text


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_a_broken_rights_record_or_encoding_fails_closed(case: str) -> None:
    with pytest.raises(src.SourceError):
        src.parse_capabilities(BROKEN[case])
    if case not in SCHEMA_BLIND:
        assert list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(BROKEN[case]))
