"""EPIC-058 Lote 3: the STAC provider of the INPE (CBERS-4A WPM L4, panchromatic BAND0
only) through the source gateway, and the CRS of what it returns (D4, D5, D6, REQ-CRS-007).

The pages are recorded responses (fixtures/) served by the trusted local mirror of
conftest.py; the CI never reaches the network."""

import copy
import io
import json
import warnings
from dataclasses import replace
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
from conftest import Handler
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Refused
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.gateway import SourceGateway
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.stac import StacProvider
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.stac_commands import (
    source_stac_file,
)
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
INPE = ROOT / "infra/sources/inpe-bdc"
FIXTURES = Path(__file__).parent / "fixtures"
HOST = "espelho.local"
ITEMS = "/bdc/stac/v1/collections/CB4A-WPM-L4-DN-1/items"
DATA = "/bdc/data/CB4A-WPM-L4-DN/2025_07"
GEOJSON = {"Content-Type": "application/geo+json"}
TIFF = {"Content-Type": "image/tiff"}
AREA = (-48.3, -14.0, -47.3, -13.0)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def resolver(host: str, port: int) -> list[str]:
    assert host == HOST, host
    return ["127.0.0.1"]


def geotiff(crs: str | None) -> bytes:
    profile = {"driver": "GTiff", "width": 8, "height": 8, "count": 1, "dtype": "uint8"}
    if crs == "EPSG:3857":
        transform = from_origin(-5370000.0, -1450000.0, 10.0, 10.0)
    else:
        transform = from_origin(200000.0, 8500000.0, 2.0, 2.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with MemoryFile() as memory:
            with memory.open(crs=crs, transform=transform, **profile) as dst:
                dst.write(np.full((1, 8, 8), 7, np.uint8))
            return bytes(memory.read())


def serve(mirror: str) -> str:
    """Routes for the recorded pages and one BAND0 file per item; returns the base URL."""
    port = mirror.rsplit(":", 1)[1]
    base = f"http://{HOST}:{port}"
    for name, path in (
        ("stac-inpe-pagina-1.json", ITEMS),
        ("stac-inpe-pagina-2.json", ITEMS + "-pagina-2"),
    ):
        body = (FIXTURES / name).read_text(encoding="utf-8").replace("{base}", base)
        Handler.routes[path] = (200, GEOJSON, body.encode())
    files = {
        "CBERS_4A_WPM_20250712_207_129_L4": "EPSG:32723",  # accepted, declared nothing
        "CBERS_4A_WPM_20250712_207_130_L4": "EPSG:32723",  # declared 32722: mismatch
        "CBERS_4A_WPM_20250712_208_129_L4": "EPSG:3857",  # not accepted from the INPE
        "CBERS_4A_WPM_20250712_208_130_L4": None,  # no CRS at all
    }
    for item, crs in files.items():
        Handler.routes[f"{DATA}/{item}/{item}_BAND0.tif"] = (200, TIFF, geotiff(crs))
    return base


def setup(mirror: str, tmp_path: Path, **policy_changes: Any) -> tuple[StacProvider, SourceGateway]:
    base = serve(mirror)
    document = _load(INPE / "stac-provider.json")
    for capability in ("search", "metadata", "download"):
        document["capabilities"]["capabilities"][capability] = {"hosts": [HOST]}
    config = replace(src.parse_stac_config(document), api_root=f"{base}/bdc/stac/v1")
    policy_document = _load(INPE / "egress-policy.json") | {"trusted_networks": ["127.0.0.0/8"]}
    policy = src.parse_policy(policy_document | policy_changes)
    provider = StacProvider(config, policy, tmp_path, resolver=resolver)
    gateway = SourceGateway(policy, [provider], tmp_path, src.Budget(5, 10**9), resolver=resolver)
    return provider, gateway


def test_web_service_capability_crs_negotiation_and_actual_response_validation(
    mirror: str, tmp_path: Path
) -> None:
    """REQ-CRS-007: the STAC provider is used only in the CRSs it is configured for: an
    item that declares another is never offered, and the CRS of every file it returns is
    read and must be the declared one (when declared) and an accepted one; otherwise the
    download is refused (crs_blocked) and nothing is left in quarantine."""
    provider, gateway = setup(mirror, tmp_path)
    found = provider.search(AREA, "2025-07-01/2025-07-31")
    assert found.pages == 2
    ids = [item.offer.asset_id for item in found.items]
    assert ids == [
        "CBERS_4A_WPM_20250712_207_129_L4/BAND0",
        "CBERS_4A_WPM_20250712_207_130_L4/BAND0",
        "CBERS_4A_WPM_20250712_208_129_L4/BAND0",
        "CBERS_4A_WPM_20250712_208_130_L4/BAND0",
    ]
    assert found.skipped == [
        "CBERS_4A_WPM_20250712_207_131_L4: crs_not_supported: EPSG:3857",
        "CBERS_4A_WPM_20250712_207_132_L4: item sem o asset BAND0",
    ]
    offers = {item.item_id: item.offer for item in found.items}
    accepted = offers["CBERS_4A_WPM_20250712_207_129_L4"]
    assert accepted.media_type == "image/tiff" and accepted.crs is None
    assert accepted.sha256 is None and accepted.size_bytes == 1000  # sha1 multihash ignored
    assert offers["CBERS_4A_WPM_20250712_208_130_L4"].sha256 == "cd" * 32

    download = gateway.download(accepted)
    assert {"event": "crs_checked", "crs": "EPSG:32723"} in download.audit
    assert download.rights["attribution"] == "CBERS-4A/WPM, INPE"
    reasons = {}
    for item in ("CBERS_4A_WPM_20250712_207_130_L4", "CBERS_4A_WPM_20250712_208_129_L4"):
        with pytest.raises(Refused) as refused:
            gateway.download(offers[item])
        assert refused.value.code == "crs_blocked"
        reasons[item] = str(refused.value)
    assert "EPSG:32722" in reasons["CBERS_4A_WPM_20250712_207_130_L4"]
    assert "não é aceito" in reasons["CBERS_4A_WPM_20250712_208_129_L4"]
    no_crs = replace(offers["CBERS_4A_WPM_20250712_208_130_L4"], sha256=None)
    with pytest.raises(Refused) as missing:
        gateway.download(no_crs)
    assert missing.value.code == "crs_blocked" and "não tem CRS" in str(missing.value)
    assert sorted(p.name for p in tmp_path.iterdir()) == [download.path.name]


def test_an_offline_policy_searches_nothing(mirror: str, tmp_path: Path) -> None:
    provider, _ = setup(mirror, tmp_path, mode="offline")
    with pytest.raises(Refused) as refused:
        provider.search(AREA, "2025-07-01/2025-07-31")
    assert refused.value.code == "offline_blocked"
    out = io.StringIO()
    args = ["ops", "source-stac", str(INPE / "stac-provider.json"), "--policy"]
    args += [str(CONTRACT / "examples/egress-policy.example.json"), "--bbox", *map(str, AREA)]
    assert cli.main([*args, "--datetime", "2025-07-01/2025-07-31"], env={}, out=out) == 3
    assert json.loads(out.getvalue())["refused"] == "offline_blocked"


def test_ops_source_stac_lists_and_downloads(
    mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = serve(mirror)
    document = _load(INPE / "stac-provider.json")
    for capability in ("search", "metadata", "download"):
        document["capabilities"]["capabilities"][capability] = {"hosts": [HOST]}
    document["api_root"] = "https://espelho.invalid/bdc/stac/v1"
    config = tmp_path / "stac.json"
    config.write_text(json.dumps(document), encoding="utf-8")
    policy = tmp_path / "politica.json"
    policy.write_text(
        json.dumps(_load(INPE / "egress-policy.json") | {"trusted_networks": ["127.0.0.0/8"]}),
        encoding="utf-8",
    )
    options = {"bbox": list(AREA), "datetime": "2025-07-01/2025-07-31", "resolver": resolver}
    # api_root must be https: the first page is pointed at the http mirror instead
    monkeypatch.setattr(StacProvider, "query", lambda self, b, d: f"{base}{ITEMS}?limit=4")
    listed, code = source_stac_file(config, policy, options)
    assert code == 0 and len(listed["items"]) == 4 and len(listed["skipped"]) == 2
    assert {i["state"] for i in listed["items"]} == {"available"}
    asset = "CBERS_4A_WPM_20250712_207_129_L4/BAND0"
    quarantine = tmp_path / "quarentena"
    quarantine.mkdir()
    got, code = source_stac_file(
        config, policy, options | {"asset": asset, "quarantine": str(quarantine)}
    )
    assert code == 0 and got["rights"]["license"] == "INPE-distribuicao-sem-restricoes"
    refused, code = source_stac_file(
        config,
        policy,
        options
        | {"asset": "CBERS_4A_WPM_20250712_208_129_L4/BAND0", "quarantine": str(quarantine)},
    )
    assert code == 3 and refused["refused"] == "crs_blocked"
    assert source_stac_file(config, policy, options | {"bbox": [1, 2, 0, 3]})[1] == 1
    assert source_stac_file(config, policy, options | {"asset": "x"})[1] == 1


def test_the_query_asks_the_collection_by_area_interval_and_page_limit(
    mirror: str, tmp_path: Path
) -> None:
    provider, _ = setup(mirror, tmp_path)
    url = provider.query(AREA, "2025-07-01/2025-07-31")
    assert url.endswith(
        "/collections/CB4A-WPM-L4-DN-1/items?bbox=-48.300000%2C-14.000000%2C-47.300000%2C"
        "-13.000000&datetime=2025-07-01%2F2025-07-31&limit=100"
    )


def test_stac_configurations_agree_with_their_schema() -> None:
    schema = _load(CONTRACT / "stac-provider.schema.json")
    caps_schema = _load(CONTRACT / "provider-capabilities.schema.json")
    for path in (INPE / "stac-provider.json", CONTRACT / "examples/stac-provider.example.json"):
        document = _load(path)
        jsonschema.validate(document, schema)
        jsonschema.validate(document["capabilities"], caps_schema)
        src.parse_stac_config(document)
    inpe = src.parse_stac_config(_load(INPE / "stac-provider.json"))
    assert (inpe.collection, inpe.asset_key) == ("CB4A-WPM-L4-DN-1", "BAND0")  # pan only
    assert "EPSG:32723" in inpe.supported_crs and "EPSG:3857" not in inpe.supported_crs
    src.parse_policy(_load(INPE / "egress-policy.json"))


BROKEN = {
    "http_root": {"api_root": "http://data.inpe.br/bdc/stac/v1"},
    "slash_root": {"api_root": "https://data.inpe.br/bdc/stac/v1/"},
    "crs": {"supported_crs": ["UTM 23S"]},
    "no_crs": {"supported_crs": []},
    "pages": {"max_pages": 0},
    "asset": {"asset_key": "../BAND0"},
    "class": {"class_id": "outra-classe"},
    "version": {"schema_version": "2.0.0"},
}
SCHEMA_BLIND = {"class"}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_a_broken_stac_configuration_fails_closed(case: str) -> None:
    document = copy.deepcopy(_load(INPE / "stac-provider.json")) | BROKEN[case]
    with pytest.raises(src.SourceError):
        src.parse_stac_config(document)
    if case not in SCHEMA_BLIND:
        schema = _load(CONTRACT / "stac-provider.schema.json")
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(document))


def test_a_stac_page_without_features_is_unusable() -> None:
    config = src.parse_stac_config(_load(INPE / "stac-provider.json"))
    with pytest.raises(src.SourceError):
        src.parse_page({"type": "FeatureCollection"}, config)
    items, skipped, following = src.parse_page({"features": [{"no": "id"}], "links": []}, config)
    assert (items, following) == ([], None) and skipped == ["?: item sem id"]
