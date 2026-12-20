"""EPIC-063 Lote 3 (ADR-070 D10, REQ-GCP-002, REQ-CRS-001): the typed GCPs of the AST-10.

The Owner's round of 20/12/2026 exported the GCPs of the three validation photos of the
EPIC-060 round (TM reference), opened the 11797's in the QGIS Georeferencer over the photo,
switched one point off, one on, dragged one, saved the .points and imported it. The benchmark
keeps the 11797's version 1, both .points files and the manifests; this test checks them
again on this machine."""

import hashlib
import json
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.adapters import control_points as cpa
from dsgeorref_geo.contexts.georeferencing.adapters import control_points_command as cc
from dsgeorref_geo.contexts.georeferencing.adapters import control_points_files as files
from dsgeorref_geo.contexts.georeferencing.domain import control_points as cp
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "infra/benchmarks/corpora/ast10-mi1991"
BENCHMARK = CORPUS / "benchmark-epic-063-gcps.json"
FOLDER = CORPUS / "epic-063-gcps"
SET = "ast10-11797-positivo-landsat-tm"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _v1() -> dict[str, Any]:
    return _load(FOLDER / f"{SET}-v1.json")


def test_the_exported_versions_and_their_coordinates() -> None:
    """REQ-CRS-001 on real GCPs: each derived coordinate the Owner's machine wrote is what
    this one computes, every step comes back, and the version is the one in its manifest."""
    benchmark = _load(BENCHMARK)
    pair = next(p for p in benchmark["pairs"] if p["set_id"] == SET)
    v1 = _v1()
    assert digest(v1) == pair["manifest"]["gcps_sha256"]
    assert cp.parse_control_points(v1).spaces["reference"].crs == "EPSG:32623"
    errors = cpa.roundtrip(v1, pair["homography"])
    assert errors["target"] <= 1e-9 and errors["discovery"] <= 1e-9
    assert errors["display"] <= 1e-6 and errors["pixel_back_px"] <= 1e-6
    assert all(errors[f"{n}_back_m"] <= 1e-6 for n in cp.DERIVED)
    for entry in benchmark["pairs"]:  # the three photos: five files each, in the manifest
        manifest = entry["manifest"]
        assert len(manifest["files"]) == 5 and manifest["set_id"] == entry["set_id"]
        assert manifest["spaces"]["reference"]["crs"] == "EPSG:32623"
        assert entry["summary"]["points"] == sum(entry["summary"][s] for s in cp.STATES)
    total = benchmark["summary"]
    assert total["points"] == sum(e["summary"]["points"] for e in benchmark["pairs"])
    assert total["used"] == sum(e["summary"]["used"] for e in benchmark["pairs"])


def test_the_points_file_is_written_the_same_on_any_machine(tmp_path: Path) -> None:
    """The .points this machine writes from version 1 has the rows the Owner's had (the #CRS
    line is the PROJ build's WKT: compared as a CRS)."""
    cps = cp.parse_control_points(_v1())
    files.write_all(cps, tmp_path / f"{SET}-v1")
    ours = (tmp_path / f"{SET}-v1.points").read_text(encoding="utf-8").splitlines()
    theirs = (FOLDER / f"{SET}-v1.points").read_text(encoding="utf-8").splitlines()
    assert ours[1:] == theirs[1:]
    rows = files.read_points_file(FOLDER / f"{SET}-v1.points", cps)
    assert len(rows) == len(cps.points)


def test_the_qgis_edit_becomes_the_same_version_2(tmp_path: Path) -> None:
    """REQ-GCP-002: the file the QGIS Georeferencer saved comes back as the version the
    Owner's import wrote: the same three changes, the same points, its source named."""
    benchmark = _load(BENCHMARK)
    edit = benchmark["edit"]
    edited = FOLDER / edit["file"]
    assert hashlib.sha256(edited.read_bytes()).hexdigest() == edit["sha256"]
    (tmp_path / f"{SET}-v1.json").write_text(json.dumps(_v1()), encoding="utf-8")
    report, code = cc.import_file(edited, {"gcps": str(tmp_path / f"{SET}-v1.json"),
                                           "out": str(tmp_path), "by": "raphaelperrut",
                                           "reason": "conferido no georreferenciador"})  # fmt: skip
    assert code == cc.OK and report["changes"] == edit["result"]["changes"], report
    v1, v2 = _v1(), _load(tmp_path / f"{SET}-v2.json")
    by_change = cp.check_versions(v1, v2, digest(v1))
    assert sorted(i for ids in by_change.values() for i in ids) == sorted(edit["changed"])
    for point in v2["points"]:
        if point["point_id"] in edit["changed"]:
            kept = {k: point[k] for k in ("state", "reason", "pixel", "reference", "history")}
            assert kept == edit["changed"][point["point_id"]]
    assert v2["summary"] == edit["v2_summary"]
    assert v2["provenance"]["source"] == {"file": edit["file"], "format": "qgis_points",
                                          "sha256": edit["sha256"]}  # fmt: skip
