"""EPIC-048 Lote 3: the reviewed marginal metadata as capture metadata, only by an
explicit command, and every metadata version published as a support ArtifactSet with
its lineage (REQ-MTD-001)."""

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.artifact_provenance.adapters.artifactset import publishing
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.commands import (
    artifactset_verify_file,
)
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.loading import (
    load_profiles,
    load_registry,
)
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.ports import load_ports
from dsgeorref.contexts.artifact_provenance.domain.artifactset import ArtifactSetError
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands import (
    metadata_capture_file,
    metadata_review_file,
)
from dsgeorref_geo.contexts.georeferencing.adapters.publication import input_id

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/metadados-marginais"
EXAMPLES = CONTRACT / "examples"
FIRST = EXAMPLES / "marginal-metadata.example.json"
REVIEW = EXAMPLES / "metadata-review.example.json"
REVIEWED = EXAMPLES / "marginal-metadata-revisado.example.json"
CAPTURE = ROOT / "contracts/contexts/georeferencing/geo/saida-cog/capture-metadata.schema.json"
REQUEST = ROOT / "contracts/artifacts/artifact-publication-request.schema.json"


def _json(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_only_reviewed_fields_become_capture_metadata(tmp_path: Path) -> None:
    report, code = metadata_capture_file(REVIEWED, tmp_path / "captura.json", 1200)
    assert code == 0
    capture = _json(tmp_path / "captura.json")
    assert capture == report["document"]
    jsonschema.validate(capture, json.loads(CAPTURE.read_text(encoding="utf-8")))
    # Scale reviewed; focal only proposed; altitude rejected (and never a flying height).
    assert capture["scale_denominator"] == 60000 and capture["scan_dpi"] == 1200
    assert capture["focal_length_mm"] is None and capture["flying_height_m"] is None
    assert report["used"] == ["scale"] and "focal_length_mm" in report["left_out"]
    assert "1965-05-12" in capture["notes"] and _sha(REVIEWED) in capture["notes"]
    assert "R-12" not in capture["notes"]  # the roll was only proposed
    assert report["sha256"] == _sha(tmp_path / "captura.json")


def test_nothing_reviewed_nothing_captured(tmp_path: Path) -> None:
    report, code = metadata_capture_file(FIRST, tmp_path / "captura.json")
    assert code == 3 and "nenhum campo revisado" in report["problems"][0]
    assert not (tmp_path / "captura.json").exists()
    assert metadata_capture_file(REVIEWED, tmp_path / "c.json", -1)[1] == 1
    assert metadata_capture_file(REVIEWED, tmp_path / "c2.json")[1] == 0
    assert metadata_capture_file(REVIEWED, tmp_path / "c2.json")[1] == 3  # never overwritten


def test_the_cli_captures_with_dpi(tmp_path: Path) -> None:
    env, out = {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO()
    argv = ["ops", "metadata-capture", str(REVIEWED), "--out", str(tmp_path / "c.json")]
    assert main.main([*argv, "--scan-dpi", "800"], env, out, io.StringIO()) == 0
    assert json.loads(out.getvalue())["document"]["scan_dpi"] == 800


def test_versions_are_published_with_their_lineage(tmp_path: Path) -> None:
    kinds = load_registry()
    registry = (kinds, load_profiles(kinds))
    reviewed = tmp_path / "v2" / "metadados.json"
    assert metadata_review_file(FIRST, REVIEW, reviewed)[1] == 0
    request = _json(reviewed.with_name("metadados.publication-request.json"))
    jsonschema.validate(request, json.loads(REQUEST.read_text(encoding="utf-8")))
    document = _json(reviewed)
    expected = [
        document["photo"]["sha256"],
        document["mask_sha256"],
        document["regions_sha256"],
        _sha(FIRST),  # the version reviewed
        _sha(REVIEW),  # and the review
    ]
    assert [i["sha256"] for i in request["inputs"]] == expected
    (artifact,) = request["artifacts"]
    assert artifact["artifact_kind"] == "MARGINAL_METADATA" and artifact["role"] == "PRIMARY"
    assert artifact["lineage_inputs"] == [input_id(s) for s in expected]
    published = publishing.publish(
        request, reviewed.parent, tmp_path / "sets", load_ports(), registry
    )
    final = tmp_path / "sets" / published["artifact_set_id"]
    report, code = artifactset_verify_file(final, load_ports().describe)
    assert code == 0 and report["ok"]
    manifest = _json(final / "manifest.json")
    assert {i["sha256"] for i in manifest["inputs"]} == set(expected)


def test_a_broken_version_is_not_published(tmp_path: Path) -> None:
    kinds = load_registry()
    registry = (kinds, load_profiles(kinds))
    reviewed = tmp_path / "v2" / "metadados.json"
    assert metadata_review_file(FIRST, REVIEW, reviewed)[1] == 0
    request = _json(reviewed.with_name("metadados.publication-request.json"))
    broken = _json(reviewed)
    broken["fields"][0]["confidence"] = 7  # out of marginal-metadata 1.0.0
    reviewed.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ArtifactSetError) as refused:
        publishing.publish(request, reviewed.parent, tmp_path / "sets", load_ports(), registry)
    assert refused.value.code == "VALIDATION_HARD_FAIL"
    assert "marginal-metadata/1.0.0" in refused.value.message
    assert not any((tmp_path / "sets").glob("*/manifest.json"))
