"""EPIC-059 Lote 2: `ops reference-search` on its catalogues: the STAC of the INPE (CBERS-4A
and Landsat TM), the STAC of the USGS (MSS, an account to download), sources not searched
and a local folder (ADR-068 D3, REQ-SRC-004).

The pages are recorded responses (fixtures/) served by the trusted local mirror of
conftest.py; the CI never reaches the network."""

import io
import json
import sqlite3
import warnings
from dataclasses import replace
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
import rasterio
from conftest import Handler
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search import command
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.catalogue import (
    CatalogueFetch,
    interval,
)
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import (
    SceneError,
    parse_source_profile,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.catalogues import (
    parse_catalogues,
    parse_local_scenes,
)
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
SOURCES = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
INFRA = ROOT / "infra/sources"
SEARCH = INFRA / "busca-de-cenas"
PROFILE = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.1.0.json"
FIXTURES = Path(__file__).parent / "fixtures"
HOST = "espelho.local"
GEOJSON = {"Content-Type": "application/geo+json"}
ROUTES = {
    "/bdc/stac/v1/collections/CB4A-WPM-L4-DN-1/items": "stac-inpe-pagina-1.json",
    "/bdc/stac/v1/collections/CB4A-WPM-L4-DN-1/items-pagina-2": "stac-inpe-pagina-2.json",
    "/lgi-stac/collections/CBERS4A_WPM_L4_DN/items": "stac-inpe-nuvem.json",
    "/bdc/stac/v1/collections/landsat-2/items": "stac-bdc-landsat-pagina.json",
    "/stac-server/collections/landsat-c2l1/items": "stac-usgs-mss-pagina.json",
}
REQUEST = {
    "schema_version": "1.0.0",
    "lot_id": "lote-teste",
    "epoch": [1964, 1967],
    "photos": [
        # inside the CBERS-4A footprints of stac-inpe-pagina-1
        {"photo_id": "foto-a", "area": {"kind": "bbox", "bounds": [-48.0, -13.6, -47.9, -13.5]},
         "uncertainty_m": 100.0, "exclude_sources": []},
        # far from them, inside the Landsat footprints
        {"photo_id": "foto-b", "area": {"kind": "bbox", "bounds": [-47.2, -16.0, -47.1, -15.9]},
         "uncertainty_m": 100.0, "exclude_sources": []},
        # the same place, the TM already tried: only the MSS (an account) or a folder is left
        {"photo_id": "foto-c", "area": {"kind": "bbox", "bounds": [-47.2, -16.0, -47.1, -15.9]},
         "uncertainty_m": 100.0, "exclude_sources": ["landsat-tm"]},
        {"photo_id": "foto-d", "area": {"kind": "unknown"}, "uncertainty_m": 0.0,
         "exclude_sources": []},
    ],
}  # fmt: skip


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def resolver(host: str, port: int) -> list[str]:
    assert host == HOST, host
    return ["127.0.0.1"]


def serve(mirror: str) -> str:
    port = mirror.rsplit(":", 1)[1]
    base = f"http://{HOST}:{port}"
    for path, name in ROUTES.items():
        body = (FIXTURES / name).read_text(encoding="utf-8").replace("{base}", base)
        Handler.routes[path] = (200, GEOJSON, body.encode())
    return base


def _config(path: Path, base: str) -> src.StacConfig:
    """The configuration as written, pointed at the local mirror (https only in a file)."""
    document = _load(path)
    for capability in ("search", "metadata", "download"):
        document["capabilities"]["capabilities"][capability] = {"hosts": [HOST]}
    config = src.parse_stac_config(document)
    root = config.api_root.split("/", 3)[3]
    clouds = config.clouds and replace(
        config.clouds, api_root=f"{base}/{config.clouds.api_root.split('/', 3)[3]}"
    )
    return replace(config, api_root=f"{base}/{root}", clouds=clouds)


def _policy(**changes: Any) -> src.EgressPolicy:
    document = _load(SEARCH / "egress-policy.json") | {"trusted_networks": ["127.0.0.0/8"]}
    return src.parse_policy(document | changes)


def _fetch_factory(mirror: str, **policy_changes: Any) -> Any:
    """A `command._fetch` with the configurations pointed at the mirror."""
    base = serve(mirror)

    def fetch(profile_raw: Any, options: dict[str, Any], quarantine: Path) -> CatalogueFetch:
        profile = parse_source_profile(profile_raw)
        catalogues_path = Path(options["catalogues"])
        catalogues = parse_catalogues(_load(catalogues_path), profile)
        configs = {
            s: _config(catalogues_path.parent / str(c.provider), base)
            for s, c in catalogues.items()
            if c.kind == "stac"
        }
        folders = command._folders(options.get("folders") or [], set(catalogues))
        policy = _policy(**policy_changes)
        return CatalogueFetch(catalogues, configs, folders, policy, quarantine, resolver=resolver)

    return fetch


def _options(tmp_path: Path, **more: Any) -> dict[str, Any]:
    request = tmp_path / "pedido.json"
    request.write_text(json.dumps(REQUEST), encoding="utf-8")
    return {
        "profile": str(PROFILE),
        "catalogues": str(SEARCH / "catalogos-de-cenas.json"),
        "policy": str(SEARCH / "egress-policy.json"),
        "out": str(tmp_path / "busca"),
        **more,
    }


def _gls_folder(tmp_path: Path) -> Path:
    """A folder of the GLS1975 with one scene over foto-c (UTM 22S, 60 m)."""
    folder = tmp_path / "gls"
    folder.mkdir()
    profile = {"driver": "GTiff", "width": 2000, "height": 2000, "count": 1, "dtype": "uint8"}
    transform = from_origin(250000.0, 8300000.0, 60.0, 60.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(
            folder / "p221r071.tif", "w", crs="EPSG:32723", transform=transform, **profile
        ) as dst:
            dst.write(np.full((1, 2000, 2000), 9, np.uint8))
    index = {
        "schema_version": "1.0.0",
        "source_id": "gls1975",
        "scenes": [{"scene_id": "gls-p221r071", "file": "p221r071.tif",
                    "datetime": "1975-07-14", "cloud": None}],
    }  # fmt: skip
    (folder / "dsgeorref-scenes.json").write_text(json.dumps(index), encoding="utf-8")
    return folder


def test_the_search_configurations_agree_with_their_schemas() -> None:
    stac = _load(SOURCES / "stac-provider.schema.json")
    caps = _load(SOURCES / "provider-capabilities.schema.json")
    for name in ("inpe-bdc-landsat", "usgs-landsatlook"):
        document = _load(INFRA / name / "stac-provider.json")
        jsonschema.validate(document, stac)
        jsonschema.validate(document["capabilities"], caps)
        src.parse_stac_config(document)
    catalogues = _load(SEARCH / "catalogos-de-cenas.json")
    jsonschema.validate(catalogues, _load(CONTRACT / "scene-catalogues.schema.json"))
    found = parse_catalogues(catalogues, parse_source_profile(_load(PROFILE)))
    assert {k: v.kind for k, v in found.items()} == {
        "cbers4a-wpm-pan": "stac",
        "landsat-tm": "stac",
        "landsat-mss": "stac",
        "spot-pan": "none",
        "spot-xs": "none",  # EPIC-059 Lote 6a
        "gls1975": "none",
        "landsat-mss-mosaico": "none",  # the Owner's MSS mosaic, a local folder (20/12)
    }
    for source_id, catalogue in found.items():  # every provider named exists and agrees
        if catalogue.kind == "stac":
            config = src.parse_stac_config(_load(SEARCH / str(catalogue.provider)))
            source = parse_source_profile(_load(PROFILE)).source(source_id)
            assert (config.capabilities.provider_id, config.class_id) == (
                source.provider_id,
                source.class_id,
            )
    example = _load(CONTRACT / "examples/local-scenes.example.json")
    jsonschema.validate(example, _load(CONTRACT / "local-scenes.schema.json"))
    assert parse_local_scenes(example, "gls1975")[0].file == "p221r071_1975.tif"
    src.parse_policy(_load(SEARCH / "egress-policy.json"))


def test_the_query_asks_the_years_within_the_source() -> None:
    source = parse_source_profile(_load(PROFILE)).source("landsat-tm")
    assert interval(source, None) == "1982-01-01T00:00:00Z/2013-12-31T23:59:59Z"
    assert interval(source, (1975, 1990)) == "1982-01-01T00:00:00Z/1990-12-31T23:59:59Z"
    assert interval(source, (1960, 1970)) is None  # no overlap: nothing asked
    cbers = parse_source_profile(_load(PROFILE)).source("cbers4a-wpm-pan")
    assert interval(cbers, None) == "2020-01-01T00:00:00Z/.."


def test_reference_search_on_the_catalogues(
    mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """foto-a is covered by a CBERS-4A scene at step 0, foto-b by the Landsat TM at step 1;
    foto-c, with the TM excluded, finds only the MSS of the USGS, which needs an account:
    seen, ranked and never chosen; SPOT and GLS1975 are not searched and say why."""
    monkeypatch.setattr(command, "_fetch", _fetch_factory(mirror))
    options = _options(tmp_path)
    report, code = command.reference_search_file(tmp_path / "pedido.json", options)
    assert code == command.PARTIAL, report
    assert report["photos"] == {"covered": 2, "uncovered": 1, "refused": 1}
    chosen = {c["source_id"]: c["availability"] for c in report["chosen"]}
    assert chosen == {"cbers4a-wpm-pan": "available", "landsat-tm": "available"}
    sources = report["sources"]
    assert sources["landsat-mss"]["scenes"] == 1  # the TM item of the USGS left out
    # the ETM+ (LE07_) left out; not asked at step 2, where every pending photo excludes it
    assert (sources["landsat-tm"]["queries"], sources["landsat-tm"]["scenes"]) == (1, 2)
    assert sources["spot-pan"]["problems"][0].startswith("não pesquisada: SPOT World Heritage")
    assert sources["gls1975"]["kind"] == "none" and sources["gls1975"]["scenes"] == 0

    out = Path(options["out"])
    document = _load(out / "reference-search.json")
    jsonschema.validate(document, _load(CONTRACT / "reference-search.schema.json"))
    scenes = {s["scene_id"]: s for s in document["scenes"]}
    mss = scenes["LM05_L1TP_221071_19840601_20200907_02_T2"]
    assert (mss["availability"], mss["cloud"], mss["size_bytes"]) == (
        "requires_authorization",
        0.0,
        None,
    )
    tm = scenes["LT05_L2SP_221071_19851219_20200918_02_T1"]
    assert (tm["availability"], tm["cloud"], tm["size_bytes"]) == ("available", 10.0, 52000000)
    assert tm["footprint"][0] == [-47.5, -16.3]
    photos = {p["photo_id"]: p for p in document["photos"]}
    assert (photos["foto-a"]["step"], photos["foto-b"]["step"]) == (0, 1)
    assert photos["foto-c"]["status"] == "uncovered"
    ranked = [r for step in document["steps"] for r in step["ranked"]]
    assert {r["reason"] for r in ranked if r["scene_id"] == mss["scene_id"]} == {
        "requires_authorization"
    }
    lines = (out / "urls.txt").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and not any(line.startswith("#") for line in lines)
    with sqlite3.connect(out / "reference-search.gpkg") as db:
        counts = {
            name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("fotos", "cenas", "escolhidas")
        }
        styled = db.execute("SELECT f_table_name FROM layer_styles ORDER BY 1").fetchall()
    assert counts == {"fotos": 3, "cenas": len(document["scenes"]), "escolhidas": 2}
    assert [s[0] for s in styled] == ["cenas", "escolhidas", "fotos"]


def test_a_local_folder_answers_for_its_source(
    mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the GLS1975 downloaded to a folder, foto-c is covered by it at step 2."""
    monkeypatch.setattr(command, "_fetch", _fetch_factory(mirror))
    folder = _gls_folder(tmp_path)
    options = _options(tmp_path, folders=[f"gls1975={folder}"])
    report, code = command.reference_search_file(tmp_path / "pedido.json", options)
    assert code == command.OK, report
    assert report["photos"] == {"covered": 3, "refused": 1}
    assert {"source_id": "gls1975", "scene_id": "gls-p221r071"}.items() <= next(
        c for c in report["chosen"] if c["source_id"] == "gls1975"
    ).items()
    assert report["sources"]["gls1975"] == {"kind": "folder", "queries": 1, "scenes": 1,
                                             "problems": []}  # fmt: skip
    urls = (Path(options["out"]) / "urls.txt").read_text(encoding="utf-8")
    assert str(folder / "p221r071.tif") in urls


def test_an_offline_policy_searches_nothing_and_says_so(
    mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "_fetch", _fetch_factory(mirror, mode="offline"))
    report, code = command.reference_search_file(tmp_path / "pedido.json", _options(tmp_path))
    assert code == command.PARTIAL
    assert report["photos"] == {"uncovered": 3, "refused": 1} and report["chosen"] == []
    assert report["sources"]["cbers4a-wpm-pan"]["problems"][0].startswith("Refused")


@pytest.mark.parametrize(
    "case",
    ["out_not_empty", "folder_of_another_source", "folder_unknown_source", "catalogue_missing"],
)
def test_unusable_inputs_write_nothing(
    case: str, mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "_fetch", _fetch_factory(mirror))
    options = _options(tmp_path)
    out = Path(options["out"])
    if case == "out_not_empty":
        out.mkdir()
        (out / "outro.txt").write_text("x", encoding="utf-8")
    elif case == "folder_of_another_source":
        options["folders"] = [f"spot-pan={_gls_folder(tmp_path)}"]
    elif case == "folder_unknown_source":
        options["folders"] = [f"sentinel={tmp_path}"]
    else:
        catalogues = _load(SEARCH / "catalogos-de-cenas.json")
        catalogues["sources"] = catalogues["sources"][:-1]
        copy = tmp_path / "catalogos.json"
        copy.write_text(json.dumps(catalogues), encoding="utf-8")
        options["catalogues"] = str(copy)
    report, code = command.reference_search_file(tmp_path / "pedido.json", options)
    assert code == command.UNUSABLE and report["ok"] is False
    assert not (out / "reference-search.json").exists()


def test_a_broken_local_index_fails_closed() -> None:
    good = {"schema_version": "1.0.0", "source_id": "gls1975",
            "scenes": [{"scene_id": "a", "file": "a.tif", "datetime": "1975-01-01",
                        "cloud": None}]}  # fmt: skip
    for broken in (
        {**good, "schema_version": "2.0.0"},
        {**good, "scenes": [{**good["scenes"][0], "file": "../fora.tif"}]},
        {**good, "scenes": [{**good["scenes"][0], "file": "/abs.tif"}]},
        {**good, "scenes": [{**good["scenes"][0], "cloud": 120}]},
        {**good, "scenes": good["scenes"] * 2},
    ):
        with pytest.raises(SceneError):
            parse_local_scenes(broken, "gls1975")


def test_ops_reference_search_runs_from_the_cli(tmp_path: Path) -> None:
    """The command of the CLI, offline: nothing searched, everything said and written."""
    from dsgeorref.contexts.operator_experience.adapters.cli import main as cli

    options = _options(tmp_path)
    offline = tmp_path / "offline.json"
    policy = _load(SEARCH / "egress-policy.json") | {"mode": "offline"}
    offline.write_text(json.dumps(policy), encoding="utf-8")
    args = ["ops", "reference-search", str(tmp_path / "pedido.json"), "--profile"]
    args += [options["profile"], "--catalogues", options["catalogues"], "--policy", str(offline)]
    out = io.StringIO()
    assert cli.main([*args, "--out", options["out"]], env={}, out=out) == command.PARTIAL
    report = json.loads(out.getvalue())
    assert report["files"] == ["reference-search.json", "reference-search.gpkg", "urls.txt"]
    assert report["search_id"] == "busca" and report["chosen"] == []


def _served_tiff(gain: int) -> bytes:
    """A small Landsat-like band, UTM 23N (as the USGS publishes), as the server sends it."""
    from rasterio.io import MemoryFile

    grid = from_origin(250000.0, -1700000.0, 30.0, 30.0)
    profile = {"driver": "GTiff", "width": 64, "height": 64, "count": 1, "dtype": "uint16",
               "crs": "EPSG:32623", "transform": grid}  # fmt: skip
    with MemoryFile() as memory:
        with memory.open(**profile) as dst:
            dst.write(np.full((1, 64, 64), gain, np.uint16))
        return bytes(memory.read())


def test_the_files_of_a_catalogue_scene_are_downloaded_through_the_gateway(
    mirror: str, tmp_path: Path
) -> None:
    """EPIC-059 Lote 5a: the scene's own band and its sibling, from the same folder of the
    server, each one a download of the gateway (policy, provider, CRS checked); a file
    already in the folder is not asked again."""
    from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.downloading import (
        SceneDownloads,
    )

    port = mirror.rsplit(":", 1)[1]
    folder = "/bdc/data/landsat"
    red, green = "LT05_cena_SR_B3.tif", "LT05_cena_SR_B2.tif"
    Handler.routes[f"{folder}/{red}"] = (200, {"Content-Type": "image/tiff"}, _served_tiff(900))
    Handler.routes[f"{folder}/{green}"] = (200, {"Content-Type": "image/tiff"}, _served_tiff(600))
    configs = tmp_path / "fontes"
    for name in ("inpe-bdc", "inpe-bdc-landsat", "usgs-landsatlook"):
        document = _load(INFRA / name / "stac-provider.json")
        for capability in ("search", "metadata", "download"):
            document["capabilities"]["capabilities"][capability] = {"hosts": [HOST]}
        (configs / name).mkdir(parents=True)
        (configs / name / "stac-provider.json").write_text(json.dumps(document), "utf-8")
    (configs / "busca").mkdir()
    catalogues = configs / "busca" / "catalogos.json"
    catalogues.write_text((SEARCH / "catalogos-de-cenas.json").read_text("utf-8"), "utf-8")
    policy = configs / "politica.json"
    policy.write_text(json.dumps(_load(SEARCH / "egress-policy.json")
                                 | {"trusted_networks": ["127.0.0.0/8"]}), "utf-8")  # fmt: skip
    scenes = tmp_path / "cenas"
    downloads = SceneDownloads(catalogues, _load(PROFILE), policy, scenes, {"resolver": resolver})
    scene = {"scene_id": "LT05_cena", "source_id": "landsat-tm",
             "url": f"http://{HOST}:{port}{folder}/{red}", "size_bytes": None}  # fmt: skip
    downloads.fetch(scene, [red, green])
    with rasterio.open(scenes / green) as raster:
        assert (raster.crs.to_string(), int(raster.read(1)[0, 0])) == ("EPSG:32623", 600)
    assert [d["file"] for d in downloads.done] == [red, green]
    downloads.fetch(scene, [red, green])  # already there: nothing asked again
    assert len(downloads.done) == 2
    mss = scene | {"source_id": "landsat-mss", "scene_id": "LM05_cena"}
    with pytest.raises(src.SourceError):  # an account source: found, never downloaded
        downloads.fetch(mss, ["LM05_cena_B1.tif"])
    with pytest.raises(ValueError, match="sem catálogo STAC"):
        downloads.fetch(scene | {"source_id": "spot-pan"}, ["x.tif"])
