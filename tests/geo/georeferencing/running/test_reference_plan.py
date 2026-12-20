"""EPIC-059 Lote 6e: before downloading, what a round needs and how long (ADR-068 D18).

The Owner's decision of 17/12/2026: the interface shows the estimated download time before
starting, asks whether the operator already has the reference scenes and where, and otherwise
offers the lot's areas (GeoPackage) and which scenes of each sensor to download, so that the
operator may download them and give the folder; a sensor whose scenes cannot be listed gets
at least the areas."""

import json
import sqlite3
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import reference_plan as rp
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import Scene, result_document

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PROFILE = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.3.0.json"
RECIPES = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.2.0.json"
CATALOGUES = ROOT / "infra/sources/busca-de-cenas/catalogos-de-cenas.json"
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
AREA = [-47.80, -13.60, -47.70, -13.50]
BIG = ((-47.9, -13.7), (-47.6, -13.7), (-47.6, -13.4), (-47.9, -13.4), (-47.9, -13.7))
TM = "LT05_L2SP_221069_19900425_20200915_02_T1"
TM_URL = f"https://data.inpe.br/bdc/landsat/{TM}/{TM}_SR_B3.tif"
MSS = "LM02_L1TP_222069_19780311_20200907_02_T2"
MSS_URL = f"https://landsatlook.usgs.gov/data/{MSS}/{MSS}_B5.TIF"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _search(tmp_path: Path, scenes: dict[str, list[Scene]]) -> tuple[Path, Path]:
    photo = {"photo_id": "foto-1", "area": {"kind": "bbox", "bounds": AREA},
             "uncertainty_m": 0.0, "exclude_sources": ["cbers4a-wpm-pan"]}  # fmt: skip
    request = {"schema_version": "1.0.0", "lot_id": "lote-teste", "epoch": [1964, 1967],
               "photos": [photo]}  # fmt: skip

    def fetch(source: Any, *_: Any) -> list[Scene]:
        return scenes.get(source.source_id, [])

    head = {"search_id": "busca", "created_at": "2026-12-18T00:00:00+00:00"}
    document = result_document(head, request, _load(PROFILE), fetch)
    folder = tmp_path / "busca"
    folder.mkdir()
    (folder / "reference-search.json").write_text(json.dumps(document), encoding="utf-8")
    pedido = tmp_path / "pedido.json"
    pedido.write_text(json.dumps(request), encoding="utf-8")
    return folder, pedido


def _options(tmp_path: Path, pedido: Path, **more: Any) -> dict[str, Any]:
    return {"request": str(pedido), "recipes": str(RECIPES), "catalogues": str(CATALOGUES),
            "profile": str(PROFILE), "out": str(tmp_path / "plano"), "scenes": None,
            "speed_mb_s": 0.5, **more}  # fmt: skip


def _tm() -> Scene:
    return Scene(TM, "landsat-tm", "1990-04-25T13:00:00Z", 10.0, BIG, TM_URL, 60_000_000,
                 "available")  # fmt: skip


def _answers(*given: str) -> Any:
    asked: list[str] = []

    def ask(question: str, default: str | None) -> str:
        asked.append(question)
        return given[len(asked) - 1]

    ask.asked = asked  # type: ignore[attr-defined]
    return ask


def _never(question: str, default: str | None) -> str:
    raise AssertionError(f"nada a perguntar: {question}")


def test_the_time_to_download_is_shown_and_asked_before_starting(tmp_path: Path) -> None:
    search, pedido = _search(tmp_path, {"landsat-tm": [_tm()]})
    ask = _answers("1")
    report, code = rp.plan_file(search, _options(tmp_path, pedido), ask)
    assert code == rp.OK and report["decision"] == "download", report
    (row,) = report["scenes_needed"]
    assert (row["scene_id"], row["action"], row["role"]) == (TM, "download", "chosen")
    assert [f["name"] for f in row["files"]] == [f"{TM}_SR_B3.tif", f"{TM}_SR_B2.tif"]
    assert row["path_row"] == "221/069" and row["bytes"] == 120_000_000
    assert report["summary"]["minutes"] == pytest.approx(120 / 0.5 / 60, abs=0.1)
    assert "120 MB" in ask.asked[0] and "4 min" in ask.asked[0]
    listed = (tmp_path / "plano" / "baixar-landsat-tm.txt").read_text(encoding="utf-8")
    assert listed.split() == [f"{TM_URL.rsplit('/', 1)[0]}/{f['name']}" for f in row["files"]]


def test_the_operator_may_download_the_scenes_and_give_the_folder(tmp_path: Path) -> None:
    search, pedido = _search(tmp_path, {"landsat-tm": [_tm()]})
    folder = tmp_path / "minhas-cenas"
    report, code = rp.plan_file(search, _options(tmp_path, pedido), _answers("2", str(folder)))
    assert code == rp.LEFT and report["decision"] == "folder" and report["scenes"] == str(folder)
    folder.mkdir()
    for f in report["scenes_needed"][0]["files"]:
        (folder / f["name"]).write_bytes(b"x")
    report, code = rp.plan_file(
        search, _options(tmp_path, pedido, out=str(tmp_path / "plano-2"), scenes=str(folder)),
        _never,
    )  # fmt: skip
    assert code == rp.OK and report["scenes_needed"][0]["action"] == "have", report
    assert report["summary"]["bytes"] == 0


def test_scenes_behind_an_account_and_sources_without_a_catalogue(tmp_path: Path) -> None:
    """The AST-10's 03709 (17/12/2026): the USGS listed 239 MSS scenes, all behind a login, and
    the SPOT has no catalogue: the plan names the best MSS with the portal and the index to
    save beside them, and gives the SPOT at least the area."""
    mss = Scene(MSS, "landsat-mss", "1978-03-11T12:00:00Z", 0.0, BIG, MSS_URL, None,
                "requires_authorization")  # fmt: skip  # the USGS gives no size
    search, pedido = _search(tmp_path, {"landsat-mss": [mss]})
    ask = _answers("2", "D:/mss")
    report, code = rp.plan_file(search, _options(tmp_path, pedido), ask)
    assert code == rp.LEFT, report
    assert "Faltam 1 cenas, tamanho desconhecido" in ask.asked[0]  # was "0 MB" on 18/12
    (row,) = report["scenes_needed"]
    assert (row["scene_id"], row["role"], row["action"]) == (MSS, "account", "account")
    assert "EarthExplorer" in report["portals"]["landsat-mss"]
    (waiting,) = report["areas_without_catalogue"]
    assert waiting["sources"] == ["spot-pan", "spot-xs"] and waiting["bounds"] == AREA
    assert waiting["note"] == "sem catálogo: buscar pela área"
    out = tmp_path / "plano"
    index = _load(out / "indice-landsat-mss.json")
    jsonschema.validate(index, _load(CONTRACT / "local-scenes.schema.json"))
    assert index["scenes"][0]["file"] == f"{MSS}_B5.TIF"
    with sqlite3.connect(out / "plano.gpkg") as db:
        tables = {r[0] for r in db.execute("select table_name from gpkg_contents")}
        assert tables == {"areas", "cenas"}
        assert db.execute("select action from cenas").fetchall() == [("account",)]
        assert db.execute("select note from areas").fetchall() == [(waiting["note"],)]


def test_an_answer_that_is_not_an_option_is_refused(tmp_path: Path) -> None:
    search, pedido = _search(tmp_path, {"landsat-tm": [_tm()]})
    report, code = rp.plan_file(search, _options(tmp_path, pedido), _answers("3"))
    assert code == rp.UNUSABLE and "resposta inválida" in report["problems"][0]
    assert rp.no_terminal("baixar?", "1") == "1"


NEIGHBOUR = "LT05_L2SP_222069_19900502_20200915_02_T1"


def _neighbour() -> Scene:
    url = f"https://data.inpe.br/bdc/landsat/{NEIGHBOUR}/{NEIGHBOUR}_SR_B3.tif"
    return Scene(NEIGHBOUR, "landsat-tm", "1990-05-02T13:00:00Z", 30.0, BIG, url, 50_000_000,
                 "available")  # fmt: skip


def test_the_scenes_the_mosaic_may_need_are_counted_apart(tmp_path: Path) -> None:
    """The Owner's run of 18/12/2026: the plan showed 2 scenes, 241 MB, missing, but the
    chosen TM and the one that had completed the photo were already in the folder; the other
    two were only the mosaic's possible ones, downloaded one at a time and only if needed."""
    search, pedido = _search(tmp_path, {"landsat-tm": [_tm(), _neighbour()]})
    ask = _answers("1")
    report, code = rp.plan_file(search, _options(tmp_path, pedido), ask)
    assert code == rp.OK, report
    roles = {r["scene_id"]: r["role"] for r in report["scenes_needed"]}
    assert roles == {TM: "chosen", NEIGHBOUR: "possible"}
    summary = report["summary"]
    assert (summary["bytes"], summary["possible_bytes"]) == (120_000_000, 100_000_000)
    assert "e até 1 para completar o mosaico, 100 MB" in ask.asked[0]
    folder = tmp_path / "cenas"
    folder.mkdir()
    for f in next(r for r in report["scenes_needed"] if r["scene_id"] == TM)["files"]:
        (folder / f["name"]).write_bytes(b"x")
    options = _options(tmp_path, pedido, out=str(tmp_path / "plano-2"), scenes=str(folder))
    report, code = rp.plan_file(search, options, _never)  # the chosen one is there: no question
    assert code == rp.OK and report["decision"] == "download", report
    assert report["summary"]["bytes"] == 0 and report["summary"]["possible_bytes"] == 100_000_000
