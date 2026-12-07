"""EPIC-027 Lote 1: egress policy, provider capabilities and the availability of each
offer (REQ-SRC-002, ADR-047) — schema, examples and the fail-closed domain agree."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"


def _load(name: str) -> dict[str, Any]:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


POLICY_SCHEMA, CAPS_SCHEMA = (
    _load("egress-policy.schema.json"),
    _load("provider-capabilities.schema.json"),
)
OFFLINE, RESTRICTED = (
    _load("examples/egress-policy.example.json"),
    _load("examples/egress-policy-restricted.example.json"),
)
CAPS = _load("examples/provider-capabilities.example.json")
PROVIDER = src.parse_capabilities(CAPS)
URL = "https://dados.exemplo.org/ortho/folha-1991.tif"


def offer(class_id: str = "ortho-livre", **changes: Any) -> src.Offer:
    base = {
        "provider_id": "catalogo-exemplo",
        "class_id": class_id,
        "asset_id": "folha-1991",
        "url": URL,
        "media_type": "image/tiff",
        "size_bytes": 10_000_000,
    }
    return src.Offer(**{**base, **changes})


def policy(document: dict[str, Any] = RESTRICTED, **changes: Any) -> src.EgressPolicy:
    return src.parse_policy({**copy.deepcopy(document), **changes})


@pytest.mark.parametrize(
    ("schema", "example"),
    [(POLICY_SCHEMA, OFFLINE), (POLICY_SCHEMA, RESTRICTED), (CAPS_SCHEMA, CAPS)],
)
def test_examples_agree_with_their_schema(schema: dict[str, Any], example: dict[str, Any]) -> None:
    jsonschema.validate(example, schema)


def test_the_default_policy_is_offline_and_reaches_nothing() -> None:
    default = src.parse_policy(OFFLINE)
    assert (
        default.mode == "offline" and not default.allowed_providers and not default.trusted_networks
    )
    assert src.decide(offer(), PROVIDER, default).state == "offline_blocked"


def test_free_download_only_and_purchase_blocked() -> None:
    """REQ-SRC-002: only free, authorization-free, licensed assets are downloadable; a paid
    or unknown-cost asset is blocked, and no capability to buy, order or pay exists."""
    states = {c: src.decide(offer(c), PROVIDER, policy()).state for c in PROVIDER.classes}
    assert states == {
        "ortho-livre": "available",
        "ortho-com-conta": "requires_authorization",
        "alta-resolucao-paga": "paid_blocked",
        "sem-classificacao": "unknown_cost_blocked",
    }
    assert src.decide(offer("nao-declarada"), PROVIDER, policy()).state == "unclassified_blocked"
    assert [s for s in src.STATES if "purchase" in s or "order" in s] == []
    for capability in ("purchase", "order", "billing"):
        document = copy.deepcopy(CAPS)
        document["capabilities"][capability] = {"hosts": ["loja.exemplo.org"]}
        with pytest.raises(src.SourceError):
            src.parse_capabilities(document)
        assert list(jsonschema.Draft202012Validator(CAPS_SCHEMA).iter_errors(document))


def test_unlicensed_free_class_is_blocked() -> None:
    document = copy.deepcopy(CAPS)
    document["asset_classes"][0]["license"] = None
    assert (
        src.decide(offer(), src.parse_capabilities(document), policy()).state
        == "unlicensed_blocked"
    )


@pytest.mark.parametrize(
    ("changes", "state"),
    [
        ({"url": "http://dados.exemplo.org/a.tif"}, "host_not_allowed"),
        ({"url": "https://user:senha@dados.exemplo.org/a.tif"}, "host_not_allowed"),
        ({"url": "https://dados.exemplo.org:8443/a.tif"}, "host_not_allowed"),
        ({"url": "https://outro.exemplo.org/a.tif"}, "host_not_allowed"),
        ({"url": "https://169.254.169.254/latest/meta-data"}, "host_not_allowed"),
        ({"url": "nao é url"}, "host_not_allowed"),
        ({"media_type": "text/html"}, "content_type_blocked"),
        ({"size_bytes": 10**12}, "too_large_blocked"),
        ({"provider_id": "outro-provider"}, "provider_not_allowed"),
    ],
)
def test_offers_outside_the_policy_are_blocked(changes: dict[str, Any], state: str) -> None:
    assert src.decide(offer(**changes), PROVIDER, policy()).state == state


def test_connected_mode_drops_the_host_list_but_not_the_rest() -> None:
    connected = policy(mode="connected")
    assert src.decide(
        offer(url="https://outro.exemplo.org/a.tif"), PROVIDER, connected
    ).downloadable
    assert (
        src.decide(offer(url="http://outro.exemplo.org/a.tif"), PROVIDER, connected).state
        == "host_not_allowed"
    )
    assert src.decide(offer("alta-resolucao-paga"), PROVIDER, connected).state == "paid_blocked"
    assert (
        src.decide(offer(), PROVIDER, policy(mode="connected", allowed_providers=[])).state
        == "provider_not_allowed"
    )


def test_a_provider_without_download_is_unavailable() -> None:
    document = copy.deepcopy(CAPS)
    document["capabilities"]["download"] = None
    assert src.decide(offer(), src.parse_capabilities(document), policy()).state == "unavailable"


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def change(document: dict[str, Any]) -> None:
        *keys, last = path.split(".")
        node: Any = document
        for key in keys:
            node = node[int(key)] if key.isdigit() else node[key]
        node[last] = value

    return change


BAD_POLICY = {
    "version": _set("schema_version", "2.0.0"),
    "mode": _set("mode", "open"),
    "unknown_key": _set("proxy", "x"),
    "zero_timeout": _set("limits.connect_timeout_s", 0),
    "too_many_redirects": _set("limits.max_redirects", 50),
    "bool_bytes": _set("limits.max_bytes", True),
    "no_content_types": _set("allowed_content_types", []),
    "bad_network": _set("trusted_networks", ["10.0.0.0/33"]),
    "host_bits_set": _set("trusted_networks", ["192.168.1.7/24"]),
    "repeated_provider": _set("allowed_providers", ["a-b", "a-b"]),
}
BAD_CAPS = {
    "version": _set("schema_version", "0.9.0"),
    "host_with_port": _set("capabilities.download.hosts", ["dados.exemplo.org:443"]),
    "uppercase_host": _set("capabilities.download.hosts", ["Dados.Exemplo.org"]),
    "empty_hosts": _set("capabilities.search.hosts", []),
    "cost": _set("asset_classes.0.cost", "cheap"),
    "authorization": _set("asset_classes.0.authorization", "token"),
    "license_http": _set("asset_classes.0.license", {"id": "x", "url": "http://x"}),
    "repeated_class": lambda d: d["asset_classes"].append(copy.deepcopy(d["asset_classes"][0])),
    "no_classes": _set("asset_classes", []),
    "bad_date": _set("terms_reviewed_at", "ontem"),
}


@pytest.mark.parametrize("case", sorted(BAD_POLICY))
def test_a_broken_policy_fails_closed(case: str) -> None:
    document = copy.deepcopy(RESTRICTED)
    BAD_POLICY[case](document)
    with pytest.raises(src.SourceError):
        src.parse_policy(document)


@pytest.mark.parametrize("case", sorted(BAD_CAPS))
def test_broken_capabilities_fail_closed(case: str) -> None:
    document = copy.deepcopy(CAPS)
    BAD_CAPS[case](document)
    with pytest.raises(src.SourceError):
        src.parse_capabilities(document)
    if case != "repeated_class":  # the schema cannot tell repeated ids apart
        assert list(jsonschema.Draft202012Validator(CAPS_SCHEMA).iter_errors(document))
