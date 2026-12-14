"""EPIC-054 Lote 2: `ops provisional-components` on the synthetic corpus (ADR-064, D1, D2).

Six photos (faixa-a-alvo-1/2, faixa-b-alvo-1/2, cena-c-alvo-1/2), each made distinct by a
tag. The margins of three were read: a-1 and a-2 on line 7, photos 0101 and 0102; b-1 on
line 8. With the manifest, a-1 and a-2 join (name sequence and metadata agree); the strip
b and the scene c have their names alone (and a look within the budget); a and b are in
conflict. With a run, the probable areas of b-1 and b-2 overlap and they join too."""

import hashlib
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import rasterio
from conftest import ROOT, build_corpus, run
from dsgeorref_geo.contexts.geometric_quality.domain import corpus
from dsgeorref_geo.contexts.georeferencing.domain.marginal import document as marginal
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/componentes-provisorios"
OCR = marginal.method("ocr", "tesseract", "5.3.4")
READ = {
    "faixa-a-alvo-1": (("flight_line", "FX 07"), ("photo_number", "N° 0101")),
    "faixa-a-alvo-2": (("flight_line", "FAIXA 7"), ("photo_number", "0102")),
    "faixa-b-alvo-1": (("flight_line", "FX 08"), ("photo_number", "0103")),
}


def _distinct(manifest: Path, root: Path) -> dict[str, Any]:
    document = json.loads(manifest.read_text("utf-8"))
    for asset in document["assets"]:
        if asset["role"] == "target":
            path = root / asset["path"]
            with rasterio.open(path, "r+") as dst:
                dst.update_tags(foto=asset["asset_id"])
            data = path.read_bytes()
            asset.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return document


def _metadata(folder: Path, document: dict[str, Any]) -> None:
    folder.mkdir()
    for asset in document["assets"]:
        if asset["asset_id"] in READ:
            photo = {"sha256": asset["sha256"], "width": 1200, "height": 1100}
            fields = [marginal.entry(n, raw, 0.9, OCR, None) for n, raw in READ[asset["asset_id"]]]
            made = marginal.metadata_document(photo, "0" * 64, None, fields)
            (folder / f"{asset['asset_id']}.json").write_text(json.dumps(made), "utf-8")
    (folder / "outra-coisa.json").write_text("{}", "utf-8")  # set aside, the rest goes on


def _profile(tmp_path: Path, budget: int) -> Path:
    document = json.loads(
        (CONTRACT / "examples/provisional-components-profile.example.json").read_text("utf-8")
    )
    document["visual"].update(budget_pairs=budget, thumbnail_px=128)
    path = tmp_path / "perfil-componentes.json"
    path.write_text(json.dumps(document), "utf-8")
    return path


@pytest.fixture
def lot(tmp_path: Path, pair) -> dict[str, Any]:
    manifest, root = build_corpus(tmp_path, pair)
    document = _distinct(manifest, root)
    _metadata(tmp_path / "metadados", document)
    return {"manifest": manifest, "root": root, "document": document}


def _components(out: Path) -> tuple[dict[str, Any], list[list[str]]]:
    document = json.loads((out / "provisional-components.json").read_text("utf-8"))
    pc.parse_components(document)
    jsonschema.validate(
        document, json.loads((CONTRACT / "provisional-components.schema.json").read_text())
    )
    return document, [c["nodes"] for c in document["components"]]


def test_the_manifest_lot_joins_what_two_sources_agree_on(lot, tmp_path: Path) -> None:
    out = tmp_path / "componentes"
    args = [str(lot["manifest"]), "--profile", str(_profile(tmp_path, 2)), "--out", str(out)]
    extra = ["--metadata", str(tmp_path / "metadados"), "--root", str(lot["root"])]
    code, report = run(*args, *extra, command="provisional-components")
    assert code == 3, report  # the stray JSON file was set aside
    assert any("outra-coisa.json" in p for p in report["problems"])
    assert report["photos"] == 6 and report["joined"] == 1 and report["conflicts"] == 2
    assert report["budget"] == {"visual_examined": 2, "visual_not_examined": 3}
    assert report["clues_by_source"]["visual"] == 2  # the same landscape: they look alike
    assert report["components"] == [2, 1, 1, 1, 1]
    document, groups = _components(out)
    assert ["faixa-a-alvo-1", "faixa-a-alvo-2"] in groups
    assert document["input"]["kind"] == "manifest" and document["provisional"] is True
    link = next(
        k for k in document["links"] if (k["a"], k["b"]) == ("faixa-a-alvo-1", "faixa-a-alvo-2")
    )
    assert {c["source"] for c in link["clues"]} >= {"sequence", "metadata"}
    # A version is never written over.
    again, refused = run(*args, command="provisional-components")
    assert again == 1 and "já existe" in refused["problems"][0]


def test_the_run_adds_the_probable_areas(lot, tmp_path: Path) -> None:
    folder = tmp_path / "execucao"
    folder.mkdir()
    digest = corpus.validate(corpus.parse(lot["document"])).digest
    pairs = [p["pair_id"] for p in lot["document"]["pairs"]]
    (folder / "run.json").write_text(
        json.dumps({"corpus_digest": digest, "pairs": [{"pair_id": p} for p in pairs]}), "utf-8"
    )
    for pair_id, x0 in (("faixa-b-par-1", 0.0), ("faixa-b-par-2", 600.0)):
        candidate = {
            "status": "estimated",
            "homography": [[2.5, 0.0, x0], [0.0, -2.5, 9000.0], [0.0, 0.0, 1.0]],
            "target": {"width": 1200, "height": 1100},
            "reference": {"crs": "EPSG:32723"},
        }
        (folder / f"{pair_id}.json").write_text(json.dumps(candidate), "utf-8")
    out = tmp_path / "componentes"
    args = [str(lot["manifest"]), "--profile", str(_profile(tmp_path, 0)), "--out", str(out)]
    code, report = run(*args, "--run", str(folder), command="provisional-components")
    assert code == 0, report
    document, groups = _components(out)
    assert document["input"] == {
        "kind": "run",
        "sha256": hashlib.sha256((folder / "run.json").read_bytes()).hexdigest(),
    }
    assert ["faixa-b-alvo-1", "faixa-b-alvo-2"] in groups  # names and areas (80%) agree
    assert report["clues_by_source"]["footprint"] == 1
    (folder / "run.json").write_text(json.dumps({"corpus_digest": "0" * 64, "pairs": []}))
    code, report = run(
        *args[:-1], str(tmp_path / "outra"), "--run", str(folder), command="provisional-components"
    )
    assert code == 1 and "outro corpus" in report["problems"][0]
