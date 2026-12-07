"""EPIC-027 Lote 3: the source gateway by capabilities — availability before any network,
the run's budget, the provider's hosts, and `ops source-fetch` (REQ-SRC-001, REQ-SRC-002)."""

import copy
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Refused
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.commands import source_fetch_file
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.gateway import (
    CatalogProvider,
    SourceGateway,
)
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
BODY = bytes(range(256)) * 400  # as the mirror serves (conftest.py)
HOST = "espelho.local"


def _load(name: str) -> dict[str, Any]:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def resolver(host: str, port: int) -> list[str]:
    """The mirror's name resolves to the trusted 127.0.0.1; anything else is a test bug."""
    assert host == HOST, host
    return ["127.0.0.1"]


def catalog(mirror: str, sha: str | None = None) -> dict[str, Any]:
    port = mirror.rsplit(":", 1)[1]
    document = _load("examples/static-catalog.example.json")
    document["capabilities"]["capabilities"]["download"]["hosts"] = [HOST]
    for offer in document["offers"]:
        offer["url"] = f"http://{HOST}:{port}/ok.tif"
    document["offers"][0]["sha256"] = sha
    return document


def policy(**changes: Any) -> dict[str, Any]:
    document = _load("examples/egress-policy-restricted.example.json")
    document["trusted_networks"] = ["127.0.0.0/8"]
    document.update(changes)
    return document


def gateway(
    mirror: str, tmp_path: Path, budget: src.Budget | None = None, **changes: Any
) -> SourceGateway:
    provider = CatalogProvider(src.parse_catalog(catalog(mirror)))
    return SourceGateway(
        src.parse_policy(policy(**changes)),
        [provider],
        tmp_path,
        budget or src.Budget(5, 10**9),
        resolver=resolver,
    )


def test_the_catalog_example_agrees_with_its_schemas() -> None:
    document = _load("examples/static-catalog.example.json")
    jsonschema.validate(document, _load("static-catalog.schema.json"))
    jsonschema.validate(document["capabilities"], _load("provider-capabilities.schema.json"))
    assert len(src.parse_catalog(document).offers) == 4


def test_only_the_free_offer_is_downloaded(tmp_path: Path, mirror: str) -> None:
    g = gateway(mirror, tmp_path)
    states = {o.asset_id: a.state for o, a in g.offers()}
    assert states == {
        "folha-1991-livre": "available",
        "folha-1991-conta": "requires_authorization",
        "folha-1991-paga": "paid_blocked",
        "folha-1991-sem-classe": "unknown_cost_blocked",
    }
    record = g.download(g.providers["catalogo-exemplo"].catalog.offers["folha-1991-livre"])
    assert record.sha256 == hashlib.sha256(BODY).hexdigest() and record.path.read_bytes() == BODY


@pytest.mark.parametrize("asset", ["folha-1991-conta", "folha-1991-paga", "folha-1991-sem-classe"])
def test_a_blocked_offer_never_reaches_the_network(tmp_path: Path, mirror: str, asset: str) -> None:
    calls: list[str] = []
    g = gateway(mirror, tmp_path)
    g.resolver = lambda host, port: calls.append(host) or ["127.0.0.1"]  # type: ignore[assignment,func-returns-value]
    with pytest.raises(Refused):
        g.download(g.providers["catalogo-exemplo"].catalog.offers[asset])
    assert calls == [] and list(tmp_path.iterdir()) == []


def test_the_budget_of_a_run(tmp_path: Path, mirror: str) -> None:
    offer = (
        gateway(mirror, tmp_path).providers["catalogo-exemplo"].catalog.offers["folha-1991-livre"]
    )
    g = gateway(mirror, tmp_path, src.Budget(1, 10**9))
    g.download(offer)
    assert (g.budget.downloads, g.budget.bytes) == (0, 10**9 - len(BODY))
    with pytest.raises(Refused, match="budget_exhausted"):
        g.download(offer)
    small = gateway(mirror, tmp_path / "b", src.Budget(3, 1000))
    with pytest.raises(Refused, match="too_large"):  # the budget's bytes cap the download
        small.download(offer)
    assert small.budget.downloads == 3


def test_a_checksum_declared_by_the_offer_is_enforced(tmp_path: Path, mirror: str) -> None:
    provider = CatalogProvider(src.parse_catalog(catalog(mirror, sha="0" * 64)))
    g = SourceGateway(
        src.parse_policy(policy()), [provider], tmp_path, src.Budget(1, 10**9), resolver=resolver
    )
    with pytest.raises(Refused, match="checksum_mismatch"):
        g.download(provider.catalog.offers["folha-1991-livre"])


@pytest.mark.parametrize(
    "case", ["purchase_capability", "offer_unknown_key", "repeated_asset", "bad_sha"]
)
def test_a_broken_catalog_fails_closed(case: str) -> None:
    document = _load("examples/static-catalog.example.json")
    if case == "purchase_capability":
        document["capabilities"]["capabilities"]["purchase"] = {"hosts": ["loja.exemplo.org"]}
    elif case == "offer_unknown_key":
        document["offers"][0]["price"] = 10
    elif case == "repeated_asset":
        document["offers"].append(copy.deepcopy(document["offers"][0]))
    else:
        document["offers"][0]["sha256"] = "abc"
    with pytest.raises(src.SourceError):
        src.parse_catalog(document)


def _files(tmp_path: Path, mirror: str, **changes: Any) -> tuple[Path, Path]:
    catalog_path, policy_path = tmp_path / "catalogo.json", tmp_path / "politica.json"
    catalog_path.write_text(json.dumps(catalog(mirror)), encoding="utf-8")
    policy_path.write_text(json.dumps(policy(**changes)), encoding="utf-8")
    return catalog_path, policy_path


def test_the_command_lists_without_network_and_downloads_on_request(
    tmp_path: Path, mirror: str
) -> None:
    catalog_path, policy_path = _files(tmp_path, mirror)
    report, code = source_fetch_file(catalog_path, policy_path, {"resolver": resolver})
    assert code == 0 and next(o["state"] for o in report["offers"]) == "available"
    options = {"asset": "folha-1991-livre", "quarantine": str(tmp_path / "q"), "resolver": resolver}
    report, code = source_fetch_file(catalog_path, policy_path, options)
    assert code == 0 and report["bytes"] == len(BODY) and report["budget_left"]["downloads"] == 0
    report, code = source_fetch_file(
        catalog_path, policy_path, {**options, "asset": "folha-1991-paga"}
    )
    assert code == 3 and report["refused"] == "paid_blocked"


def run(*argv: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", "source-fetch", *argv],
        {"DSGEOREF_LANGUAGE": "pt-BR"},
        out,
        err,
        session=lambda _e: None,
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


def test_the_cli_is_offline_by_default(tmp_path: Path, mirror: str) -> None:
    catalog_path, _ = _files(tmp_path, mirror)
    offline = CONTRACT / "examples/egress-policy.example.json"
    code, report = run(str(catalog_path), "--policy", str(offline))
    assert code == 0 and {o["state"] for o in report["offers"]} == {"offline_blocked"}
    code, report = run(
        str(catalog_path),
        "--policy",
        str(offline),
        "--asset",
        "folha-1991-livre",
        "--quarantine",
        str(tmp_path / "q"),
    )
    assert code == 3 and report["refused"] == "offline_blocked"
    assert run(str(catalog_path), "--policy", str(offline), "--asset", "folha-1991-livre")[0] == 1


def test_http_to_a_name_outside_the_trusted_networks_is_still_refused(
    tmp_path: Path, mirror: str
) -> None:
    """Trusted networks let an http offer through the decision, never through the fetch
    unless the name really resolves inside them."""
    g = gateway(mirror, tmp_path)
    g.resolver = lambda host, port: ["93.184.215.14"]  # type: ignore[assignment]
    with pytest.raises(Refused, match="host_not_allowed"):
        g.download(g.providers["catalogo-exemplo"].catalog.offers["folha-1991-livre"])
    assert list(tmp_path.iterdir()) == []
