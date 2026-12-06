"""EPIC-021 Lote 2: ground-truth files, the corpus verification and the marking import."""

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import commands, marking
from dsgeorref_geo.contexts.geometric_quality.application.corpus_verification import verify
from dsgeorref_geo.contexts.geometric_quality.domain import corpus
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.gcp import gcp_violations, parse_gcp_set

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
GCP_SCHEMA = json.loads((CONTRACT / "gcp-set.schema.json").read_text(encoding="utf-8"))
EXAMPLE = json.loads(
    (CONTRACT / "examples/corpus-manifest.example.json").read_text(encoding="utf-8")
)
GCP_EXAMPLE = json.loads((CONTRACT / "examples/gcp-set.example.json").read_text(encoding="utf-8"))
Doc = dict[str, Any]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _gcp(target: Doc, reference: Doc, gcp_set_id: str, n: int = 5) -> Doc:
    document = copy.deepcopy(GCP_EXAMPLE)
    document["gcp_set_id"] = gcp_set_id
    document["target"].update(asset_id=target["asset_id"], sha256=target["sha256"])
    document["reference"].update(asset_id=reference["asset_id"], sha256=reference["sha256"])
    document["points"] = document["points"][:n]
    return document


def _materialize(tmp: Path) -> Doc:
    """The example manifest, made real: every asset and ground-truth file on disk."""
    manifest = copy.deepcopy(EXAMPLE)
    assets = {a["asset_id"]: a for a in manifest["assets"]}
    for asset in manifest["assets"]:
        data = asset["asset_id"].encode() * 7
        (tmp / asset["path"]).parent.mkdir(parents=True, exist_ok=True)
        (tmp / asset["path"]).write_bytes(data)
        asset.update(bytes=len(data), sha256=_sha(data))
    for entry in manifest["gcp_sets"]:
        document = _gcp(
            assets[entry["target_asset_id"]],
            assets[entry["reference_asset_id"]],
            entry["gcp_set_id"],
        )
        data = json.dumps(document).encode()
        (tmp / entry["path"]).parent.mkdir(parents=True, exist_ok=True)
        (tmp / entry["path"]).write_bytes(data)
        entry.update(sha256=_sha(data), points=len(document["points"]))
    return manifest


def _write_manifest(tmp: Path, manifest: Doc) -> Path:
    path = tmp / "manifesto.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_gcp_example_is_valid_for_schema_and_domain() -> None:
    jsonschema.Draft202012Validator.check_schema(GCP_SCHEMA)
    jsonschema.validate(GCP_EXAMPLE, GCP_SCHEMA)
    gcp = parse_gcp_set(GCP_EXAMPLE)
    assert gcp_violations(gcp) == []
    assert gcp.crs == "EPSG:32723" and len(gcp.points) == 6


BROKEN_POINTS = {
    "too_few": (lambda d: d.update(points=d["points"][:3]), "menos de 4"),
    "duplicate_id": (lambda d: d["points"][1].update(point_id=1), "repetido"),
    "same_target_place": (
        lambda d: d["points"][1].update(target_px=d["points"][0]["target_px"]),
        "repetido no alvo",
    ),
    "outside_image": (lambda d: d["points"][0].update(target_px=[6000.0, 10.0]), "fora da imagem"),
    "not_finite": (lambda d: d["points"][0].update(reference_xy=[math.inf, 1.0]), "não finita"),
    "bad_crs": (lambda d: d["reference"].update(crs="UTM23S"), "EPSG"),
}


@pytest.mark.parametrize("case", sorted(BROKEN_POINTS))
def test_gcp_violations(case: str) -> None:
    document = copy.deepcopy(GCP_EXAMPLE)
    change, message = BROKEN_POINTS[case]
    change(document)
    assert any(message in item for item in gcp_violations(parse_gcp_set(document)))


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["reference"].update(axis_order="northing_easting"),
        lambda d: d["reference"].update(unit="degree"),
        lambda d: d["points"][0].update(target_px=[True, 1.0]),
        lambda d: d["points"][0].update(target_px=[1.0]),
        lambda d: d.pop("target"),
        lambda d: d.update(schema_version="0.9.0"),
    ],
)
def test_gcp_parse_fails_closed(change: Any) -> None:
    document = copy.deepcopy(GCP_EXAMPLE)
    change(document)
    with pytest.raises(corpus.CorpusError):
        parse_gcp_set(document)


def test_verify_accepts_a_complete_corpus_and_finds_root_in_env(tmp_path: Path) -> None:
    manifest = _materialize(tmp_path)
    path = _write_manifest(tmp_path / "..", manifest)
    report, code = commands.verify_file(path, None, {"DSGEOREF_CORPUS_ROOT": str(tmp_path)})
    assert (code, report["ok"], report["problems"]) == (0, True, [])
    assert report["checked"] == {"assets": 12, "gcp_sets": 6}
    assert report["corpus_digest"] == corpus.digest(manifest)


TAMPERING = {
    "missing": (lambda tmp, m: (tmp / m["assets"][0]["path"]).unlink(), "arquivo ausente"),
    "resized": (lambda tmp, m: (tmp / m["assets"][1]["path"]).write_bytes(b"x"), "tamanho"),
    "same_size_other_bytes": (
        lambda tmp, m: (tmp / m["assets"][2]["path"]).write_bytes(b"\0" * m["assets"][2]["bytes"]),
        "SHA-256 difere",
    ),
    "gcp_missing": (lambda tmp, m: (tmp / m["gcp_sets"][0]["path"]).unlink(), "arquivo ausente"),
    "gcp_count_differs": (lambda tmp, m: m["gcp_sets"][0].update(points=9), "número de pontos"),
    "gcp_of_other_target": (
        lambda tmp, m: m["assets"][0].update(sha256="0" * 64),
        "hashes de alvo",
    ),
}


@pytest.mark.parametrize("case", sorted(TAMPERING))
def test_verify_reports_every_problem(tmp_path: Path, case: str) -> None:
    manifest = _materialize(tmp_path)
    change, message = TAMPERING[case]
    change(tmp_path, manifest)
    report, code = commands.verify_file(_write_manifest(tmp_path, manifest), tmp_path, {})
    assert code == 3 and report["ok"] is False
    assert any(message in item for item in report["problems"]), report["problems"]


def test_verify_refuses_unusable_input(tmp_path: Path) -> None:
    manifest = _materialize(tmp_path)
    good = _write_manifest(tmp_path, manifest)
    assert commands.verify_file(good, None, {})[1] == 1  # no root
    assert commands.verify_file(good, tmp_path / "nada", {})[1] == 1
    unreadable = tmp_path / "quebrado.json"
    unreadable.write_text("{", encoding="utf-8")
    assert commands.verify_file(unreadable, tmp_path, {})[1] == 1
    escaping = copy.deepcopy(manifest)
    escaping["assets"][0]["path"] = "../../segredo.tif"
    report, code = commands.verify_file(_write_manifest(tmp_path, escaping), tmp_path, {})
    assert code == 1 and "fora da raiz" in report["problems"][0]
    report, code = verify({"schema_version": "9"}, None)  # type: ignore[arg-type]
    assert code == 1 and report["ok"] is False


def test_report_file(tmp_path: Path) -> None:
    report, code = commands.report_file(_write_manifest(tmp_path, copy.deepcopy(EXAMPLE)))
    assert code == 0 and report["gaps"] == ["decade=2020"]
    broken = copy.deepcopy(EXAMPLE)
    broken["pairs"][0].pop("gcp_set_id")
    report, code = commands.report_file(_write_manifest(tmp_path, broken))
    assert code == 1 and "sem gabarito" in report["problems"][0]


def _marked(n: int) -> tuple[Doc, Doc]:
    points = [
        {
            "id": i + 1,
            "foto": [100.0 + 300 * i, 200.0 + 250 * i],
            "ref": [1.0, 2.0],
            "ref_utm": [200000.0 + 600 * i, 8500000.0 - 500 * i],
        }
        for i in range(n)
    ]
    return {"status": "marcando", "obs": "", "pontos": points}, {"foto_px": [5400, 5280]}


IDS = {
    "gcp_set_id": "par-01-gabarito",
    "target_asset_id": "foto-01",
    "target_sha256": "a" * 64,
    "reference_asset_id": "referencia-cbers",
    "reference_sha256": "b" * 64,
    "crs": "EPSG:32723",
}


def test_marking_import_builds_valid_ground_truth() -> None:
    marked, pair = _marked(6)
    document = marking.gcp_document(marked, pair, IDS, "2026-12-05")
    jsonschema.validate(document, GCP_SCHEMA)
    gcp = parse_gcp_set(document)
    assert gcp_violations(gcp) == [] and (gcp.width, gcp.height) == (5400, 5280)
    assert gcp.points[0] == (1, 100.0, 200.0, 200000.0, 8500000.0)
    with pytest.raises(corpus.CorpusError, match="menos de 4"):
        marking.gcp_document(*_marked(3), IDS, "2026-12-05")
