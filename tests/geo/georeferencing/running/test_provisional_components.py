"""EPIC-054 Lote 2: `ops provisional-components` on the synthetic corpus (ADR-064, D1, D2).

Six photos (faixa-a-alvo-1/2, faixa-b-alvo-1/2, cena-c-alvo-1/2), each made distinct by a
tag. The margins of three were read: a-1 and a-2 on line 7, photos 0101 and 0102; b-1 on
line 8. With the manifest, a-1 and a-2 join (name sequence and metadata agree); the strip
b and the scene c have their names alone (and a look within the budget); a and b are in
conflict. With a run, the probable areas of b-1 and b-2 overlap and they join too."""

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import cv2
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


def _made(lot, tmp_path: Path, with_run: bool = True) -> tuple[Path, Path]:
    """The components of the lot with the metadata (and the run's areas)."""
    folder = tmp_path / "execucao"
    folder.mkdir()
    digest = corpus.validate(corpus.parse(lot["document"])).digest
    pairs = [{"pair_id": p["pair_id"]} for p in lot["document"]["pairs"]]
    (folder / "run.json").write_text(json.dumps({"corpus_digest": digest, "pairs": pairs}))
    for i, pair_id in enumerate(p["pair_id"] for p in lot["document"]["pairs"]):
        candidate = {
            "status": "estimated",
            "homography": [[2.5, 0.0, 600.0 * i], [0.0, -2.5, 9000.0], [0.0, 0.0, 1.0]],
            "target": {"width": 1200, "height": 1100},
            "reference": {"crs": "EPSG:32723"},
        }
        (folder / f"{pair_id}.json").write_text(json.dumps(candidate), "utf-8")
    out = tmp_path / "componentes"
    args = [str(lot["manifest"]), "--profile", str(_profile(tmp_path, 0)), "--out", str(out)]
    extra = ["--metadata", str(tmp_path / "metadados")] + (
        ["--run", str(folder)] if with_run else []
    )
    code, _ = run(*args, *extra, command="provisional-components")
    assert code == 3  # the stray metadata file
    return out, folder


def test_the_preview_draws_components_and_sheets(lot, tmp_path: Path) -> None:
    """Lote 3 (D6): the GPKG of the probable areas coloured by component, the lines between
    linked pairs, a contact sheet per component and the report."""
    components, folder = _made(lot, tmp_path)
    out = tmp_path / "preview"
    args = [str(components), "--manifest", str(lot["manifest"]), "--out", str(out)]
    code, report = run(
        *args,
        "--run",
        str(folder),
        "--root",
        str(lot["root"]),
        command="provisional-components-preview",
    )
    assert code == 0, report
    assert report["gpkg"] == "componentes.gpkg" and report["crs"] == "EPSG:32723"
    shared = [c for c in report["components"] if c["size"] > 1]
    assert shared and all(c["color"] != "#9e9e9e" and c["weakest_join"] for c in shared)
    assert {c["a"] + c["b"] for c in report["conflicts"]} >= {"faixa-a-alvo-1faixa-b-alvo-1"}
    sheets = sorted(p.name for p in (out / "folhas").iterdir())
    assert sheets == sorted(f"{c['component_id']}.png" for c in shared)  # nobody alone here
    assert cv2.imread(str(out / "folhas" / sheets[0])) is not None
    db = sqlite3.connect(out / "componentes.gpkg")
    assert db.execute("PRAGMA application_id").fetchone()[0] == 0x47504B47
    rows = db.execute("SELECT geom, node_id, component_id, color FROM componentes").fetchall()
    assert len(rows) == 6 and all(r[0][:2] == b"GP" for r in rows)
    lines = db.execute("SELECT estado FROM ligacoes").fetchall()
    assert {"junta", "conflito"} <= {r[0] for r in lines}
    assert db.execute("SELECT count(*) FROM layer_styles WHERE useAsDefault").fetchone()[0] == 2
    applied = "SELECT count(*) FROM layer_styles WHERE f_table_catalog = '' AND f_table_schema = ''"
    assert db.execute(applied).fetchone()[0] == 2  # QGIS looks the default style up by these
    srs = db.execute("SELECT srs_id FROM gpkg_geometry_columns").fetchall()
    assert {r[0] for r in srs} == {32723}
    db.close()
    again, _ = run(*args, command="provisional-components-preview")
    assert again == 1  # a preview is never written over


def test_without_run_and_root_the_preview_is_the_report(lot, tmp_path: Path) -> None:
    components, _ = _made(lot, tmp_path, with_run=False)
    out = tmp_path / "preview"
    args = [str(components), "--manifest", str(lot["manifest"]), "--out", str(out)]
    code, report = run(*args, command="provisional-components-preview")
    assert code == 0 and report["gpkg"] is None and report["sheets"] == []
    assert not (out / "componentes.gpkg").exists() and (out / "preview.json").is_file()


def test_a_correction_makes_a_new_version(lot, tmp_path: Path) -> None:
    """Lote 3 (D7): who, when and why; the earlier version untouched; `previous` names it."""
    components, _ = _made(lot, tmp_path, with_run=False)
    first = (components / "provisional-components.json").read_bytes()
    asked = tmp_path / "correcoes.json"
    asked.write_text(json.dumps({
        "schema_version": "1.0.0",
        "by": "raphaelperrut",
        "reason": "vi nas folhas de contato",
        "corrections": [
            {"kind": "merge", "nodes": ["faixa-b-alvo-1", "faixa-b-alvo-2"]},
            {"kind": "move", "nodes": ["faixa-a-alvo-2"], "to": "cena-c-alvo-1", "reason": "teste"},
        ],
    }), "utf-8")  # fmt: skip
    jsonschema.validate(
        json.loads(asked.read_text()),
        json.loads((CONTRACT / "provisional-corrections.schema.json").read_text()),
    )
    out = tmp_path / "corrigido"
    code, report = run(
        str(components),
        "--correct",
        str(asked),
        "--out",
        str(out),
        command="provisional-components-correct",
    )
    assert code == 0, report
    document, groups = _components(out)
    assert (components / "provisional-components.json").read_bytes() == first
    assert document["previous"]["sha256"] == hashlib.sha256(first).hexdigest()
    assert ["faixa-b-alvo-1", "faixa-b-alvo-2"] in groups
    assert ["cena-c-alvo-1", "faixa-a-alvo-2"] in groups and ["faixa-a-alvo-1"] in groups
    fixes = document["corrections"]
    assert [f["by"] for f in fixes] == ["raphaelperrut"] * 2
    assert [f["reason"] for f in fixes] == ["vi nas folhas de contato", "teste"]
    assert report["changed"]["after"] and report["corrections"] == 2
    # Corrected again, the earlier corrections stay and the id keeps one base.
    again = tmp_path / "corrigido-2"
    asked.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "by": "x",
                "reason": "y",
                "corrections": [{"kind": "split", "nodes": ["faixa-b-alvo-2"]}],
            }
        )
    )
    code, second = run(
        str(out),
        "--correct",
        str(asked),
        "--out",
        str(again),
        command="provisional-components-correct",
    )
    assert code == 0 and second["components_id"].count("-corrigido-") == 1
    assert len(_components(again)[0]["corrections"]) == 3
    # A correction naming a photo the components do not have is refused.
    asked.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "by": "x",
                "reason": "y",
                "corrections": [{"kind": "merge", "nodes": ["faixa-a-alvo-1", "nada"]}],
            }
        )
    )
    code, refused = run(
        str(out),
        "--correct",
        str(asked),
        "--out",
        str(tmp_path / "x"),
        command="provisional-components-correct",
    )
    assert code == 1 and "desconhecida" in refused["problems"][0]


def test_the_components_against_the_ground_truth(lot, tmp_path: Path) -> None:
    """Lote 4 (D9): every synthetic photo has the same true footprint, so true neighbours
    are the pairs of each strip; a-1/a-2 were joined, b and c were not."""
    components, _ = _made(lot, tmp_path, with_run=False)
    args = [str(components), "--manifest", str(lot["manifest"]), "--root", str(lot["root"])]
    code, report = run(*args, command="provisional-components-evaluate")
    assert code == 0, report
    assert report["photos_with_truth"] == 6 and report["true_neighbours"] == 3
    assert report["links"] == {"joined": 1, "precision": 1.0, "recall": 0.3333}
    assert report["different_strips_together"] == [] and report["overlaps_across_strips"] == 12
    assert report["components"]["purity"] == 1.0
    assert "points" not in json.dumps(report)
    code, refused = run(*args[:3], command="provisional-components-evaluate")
    assert code == 1 and "raiz do corpus" in refused["problems"][0]
