"""EPIC-063 Lote 2 (ADR-070 D6-D8, REQ-GCP-002): the GCPs go out as GeoPackage, GeoJSON, CSV
and QGIS .points with a manifest, and come back as a new version."""

import csv
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.georeferencing.adapters import control_points_command as cc
from dsgeorref_geo.contexts.georeferencing.domain import control_points as cp
from dsgeorref_geo.contexts.reference_discovery.adapters import geopackage as gp
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
EXAMPLES = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/examples"
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/pontos-de-controle"
PAIR = "exemplo-sintetico"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def run(tmp_path: Path) -> Path:
    """A run folder: the example candidate and its selection, which names it by SHA-256."""
    folder = tmp_path / "execucao"
    folder.mkdir()
    shutil.copy(EXAMPLES / "homography-candidate.example.json", folder / f"{PAIR}.json")
    selection = _load(EXAMPLES / "gcp-selection.example.json")
    selection["candidate_sha256"] = _sha(folder / f"{PAIR}.json")
    (folder / f"{PAIR}.gcps.json").write_text(json.dumps(selection), encoding="utf-8")
    return folder


def _export(run: Path, out: Path, **more: Any) -> dict[str, Any]:
    report, code = cc.export_file(run, {"out": str(out), "by": "raphaelperrut", **more})
    assert code == cc.OK, report
    return report


def _import(edited: Path, gcps: Path, out: Path, **more: Any) -> tuple[dict[str, Any], int]:
    return cc.import_file(edited, {"gcps": str(gcps), "out": str(out), "by": "raphaelperrut",
                                   **more})  # fmt: skip


def _edit_geopackage(path: Path, cps: cp.ControlPoints) -> dict[str, str]:
    """As QGIS would: one used point rejected, one moved, one added."""
    used = [p for p in cps.points if p.state == "used"]
    rejected, moved = used[0], used[1]
    db = sqlite3.connect(path)
    db.execute("UPDATE gcps SET state = 'rejected', reason = 'em cima de uma nuvem' "
               "WHERE point_id = ?", (rejected.point_id,))  # fmt: skip
    x, y = moved.reference
    db.execute("UPDATE gcps SET geom = ?, pixel_col = pixel_col + 2 WHERE point_id = ?",
               (gp._blob(32723, "POINT", [(x + 8.0, y - 4.0)]), moved.point_id))  # fmt: skip
    db.execute("INSERT INTO gcps (geom, point_id, state, pixel_col, pixel_row) "
               "VALUES (?, '', 'used', 1500.5, 400.25)",
               (gp._blob(32723, "POINT", [(201234.5, 8532100.25)]),))  # fmt: skip
    db.commit()
    db.close()
    return {"rejected": rejected.point_id, "moved": moved.point_id}


def test_gcp_lifecycle_roundtrip_exports_provenance(run: Path, tmp_path: Path) -> None:
    """REQ-GCP-002: typed lifecycle, versions and provenance; the GeoPackage, GeoJSON, CSV,
    .points and manifest exports are versioned and come back without loss; an edit made in
    the files becomes the next version, which names the file it came from."""
    out = tmp_path / "gcps"
    _export(run, out)
    manifest = _load(out / f"{PAIR}-v1.gcp-export.json")
    jsonschema.validate(manifest, _load(CONTRACT / "gcp-export.schema.json"))
    assert {f["format"] for f in manifest["files"]} == {
        "ground_control_points", "geopackage", "geojson", "csv", "qgis_points"}  # fmt: skip
    assert all(_sha(out / f["name"]) == f["sha256"] for f in manifest["files"])
    v1 = _load(out / f"{PAIR}-v1.json")
    assert manifest["gcps_sha256"] == digest(v1)
    provenance = v1["provenance"]
    assert provenance["candidate_sha256"] == _sha(run / f"{PAIR}.json")
    assert provenance["selection_sha256"] == _sha(run / f"{PAIR}.gcps.json")
    for ext in (".gpkg", ".geojson", ".csv", ".points"):  # back without a change: nothing
        report, code = _import(out / f"{PAIR}-v1{ext}", out / f"{PAIR}-v1.json", tmp_path / ext)
        assert code == cc.NOTHING and report["changes"] == {}, (ext, report)
    cps = cp.parse_control_points(v1)
    touched = _edit_geopackage(out / f"{PAIR}-v1.gpkg", cps)
    report, code = _import(out / f"{PAIR}-v1.gpkg", out / f"{PAIR}-v1.json", out)
    assert code == cc.OK and report["changes"] == {"rejected": 1, "moved": 1, "added": 1}
    v2 = _load(out / f"{PAIR}-v2.json")
    assert cp.check_versions(v1, v2, digest(v1))["rejected"] == [touched["rejected"]]
    source = v2["provenance"]["source"]
    assert source["format"] == "geopackage" and source["sha256"] == _sha(out / f"{PAIR}-v1.gpkg")
    assert v2["provenance"]["origin"] == "operator_import"
    rejected = next(p for p in v2["points"] if p["point_id"] == touched["rejected"])
    assert rejected["reason"] == "em cima de uma nuvem"
    moved = next(p for p in v2["points"] if p["point_id"] == touched["moved"])
    assert moved["reference"][0] - 8.0 == next(
        p for p in v1["points"] if p["point_id"] == touched["moved"])["reference"][0]  # fmt: skip
    _export(run, out, gcps=str(out / f"{PAIR}-v2.json"))  # version 2 goes out too
    points = (out / f"{PAIR}-v2.points").read_text(encoding="utf-8").splitlines()
    discarded = next(i for i, p in enumerate(v2["points"]) if p["state"] == "discarded")
    used = next(i for i, p in enumerate(v2["points"]) if p["state"] == "used"
                and p["origin"] == "automatic" and len(p["history"]) == 1)  # fmt: skip
    for index, flag in ((discarded, "1"), (used, "0")):  # the Georeferencer's checkbox
        cells = points[index + 2].split(",")
        cells[4] = flag
        points[index + 2] = ",".join(cells)
    (out / f"{PAIR}-v2.points").write_text("\n".join(points) + "\n", encoding="utf-8")
    report, code = _import(out / f"{PAIR}-v2.points", out / f"{PAIR}-v2.json", out,
                           reason="desligado no georreferenciador")  # fmt: skip
    assert code == cc.OK and report["changes"] == {"reinstated": 1, "rejected": 1}, report
    v3 = _load(out / f"{PAIR}-v3.json")
    cp.check_versions(v2, v3, digest(v2))
    assert v3["previous_sha256"] == digest(v2)


def test_the_files_carry_every_space(run: Path, tmp_path: Path) -> None:
    out = tmp_path / "gcps"
    _export(run, out)
    v1 = _load(out / f"{PAIR}-v1.json")
    epsg, features = gp.read_points(out / f"{PAIR}-v1.gpkg", "gcps")
    assert epsg == 32723 and len(features) == len(v1["points"])
    assert [f[0] for f in features] == [tuple(p["reference"]) for p in v1["points"]]
    geojson = _load(out / f"{PAIR}-v1.geojson")
    assert [f["geometry"]["coordinates"] for f in geojson["features"]] == [
        p["discovery"] for p in v1["points"]]  # fmt: skip
    with (out / f"{PAIR}-v1.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [float(r["lon"]) for r in rows] == [p["discovery"][0] for p in v1["points"]]
    lines = (out / f"{PAIR}-v1.points").read_text(encoding="utf-8").splitlines()
    assert (
        lines[0].startswith("#CRS: PROJCRS")
        and lines[1] == "mapX,mapY,sourceX,sourceY,enable,dX,dY,residual"
    )
    first = v1["points"][0]
    assert lines[2].split(",")[:5] == [repr(first["reference"][0]), repr(first["reference"][1]),
                                       repr(first["pixel"][0]), repr(-first["pixel"][1]),
                                       "1" if first["state"] == "used" else "0"]  # fmt: skip


def test_an_edit_that_cannot_be_a_version_is_refused(run: Path, tmp_path: Path) -> None:
    out = tmp_path / "gcps"
    _export(run, out)
    gcps = out / f"{PAIR}-v1.json"
    with (out / f"{PAIR}-v1.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    cases = {}
    cases["apagado.csv"] = (rows[1:], "ausentes")
    both = [dict(r) for r in rows]
    used = next(i for i, r in enumerate(both) if r["state"] == "used")
    both[used] |= {"state": "rejected", "ref_x": str(float(both[used]["ref_x"]) + 5)}
    cases["junto.csv"] = (both, "movido e trocado")
    withdrawn = [dict(r) for r in rows]
    withdrawn[used]["state"] = "withdrawn"
    cases["retirado.csv"] = (withdrawn, "só ponto do operador")
    for name, (edited, message) in cases.items():
        with (tmp_path / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(edited)
        report, code = _import(tmp_path / name, gcps, tmp_path / "x")
        assert code == cc.UNUSABLE and message in report["problems"][0], (name, report)
    points = (out / f"{PAIR}-v1.points").read_text(encoding="utf-8").splitlines()
    (tmp_path / "outro.points").write_text("\n".join(["#CRS: EPSG:4326", *points[1:]]) + "\n")
    report, code = _import(tmp_path / "outro.points", gcps, tmp_path / "x")
    assert code == cc.UNUSABLE and "CRS da referência" in report["problems"][0]
    report, code = _import(out / f"{PAIR}-v1.csv", gcps, tmp_path / "x", by="")
    assert code == cc.UNUSABLE and "--by" in report["problems"][0]
    shutil.copy(out / f"{PAIR}-v1.csv", tmp_path / "pontos.txt")
    report, code = _import(tmp_path / "pontos.txt", gcps, tmp_path / "x")
    assert code == cc.UNUSABLE and "formato desconhecido" in report["problems"][0]


def test_a_selection_of_another_candidate_or_an_export_over_files_is_refused(
    run: Path, tmp_path: Path
) -> None:
    out = tmp_path / "gcps"
    _export(run, out)
    report, code = cc.export_file(run, {"out": str(out), "by": "raphaelperrut"})
    assert code == cc.UNUSABLE and "já existe" in report["problems"][0]
    other = json.loads((run / f"{PAIR}.json").read_text(encoding="utf-8"))
    other["candidate_id"] = "outro"
    (run / f"{PAIR}.json").write_text(json.dumps(other), encoding="utf-8")
    report, code = cc.export_file(run, {"out": str(tmp_path / "y"), "by": "raphaelperrut"})
    assert code == cc.UNUSABLE and "outro candidato" in report["problems"][0]
    report, code = cc.export_file(run, {"out": str(tmp_path / "z"), "pairs": ["nenhum"]})
    assert code == cc.UNUSABLE and "sem seleção" in report["problems"][0]


def _ops(*argv: str) -> tuple[int, dict[str, Any]]:
    import io

    from dsgeorref.contexts.operator_experience.adapters.cli import main

    def refuse(_env: Any) -> Any:
        raise AssertionError("ops gcps-* opens no session")

    out, err = io.StringIO(), io.StringIO()
    code = main.main(["ops", *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=refuse)
    return code, json.loads(out.getvalue()) if out.getvalue() else {"err": err.getvalue()}


def test_the_cli_exports_and_imports(run: Path, tmp_path: Path) -> None:
    out = tmp_path / "gcps"
    code, report = _ops("gcps-export", str(run), "--out", str(out), "--by", "raphaelperrut",
                        "--pair", PAIR)  # fmt: skip
    assert code == 0 and report["exported"][0]["version"] == 1, report
    gcps = out / f"{PAIR}-v1.json"
    code, report = _ops("gcps-import", str(out / f"{PAIR}-v1.csv"), "--gcps", str(gcps),
                        "--out", str(out), "--by", "raphaelperrut")  # fmt: skip
    assert code == 3 and report["changes"] == {}, report
