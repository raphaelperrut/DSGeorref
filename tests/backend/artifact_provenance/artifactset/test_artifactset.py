"""EPIC-046 Lote 1: the ArtifactSet manifest 2.0.0 and the independent verification of a
bundle (SPEC-005). Every way of breaking a set is caught, with its SPEC-005 code."""

import copy
import io
import json
import os
from pathlib import Path

import jsonschema
import pytest
import yaml
from conftest import IDS, write_manifest
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.commands import (
    artifactset_verify_file,
)
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.loading import (
    CONTRACTS,
    load_profiles,
    load_registry,
)
from dsgeorref.contexts.artifact_provenance.domain import artifactset as ast
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.output.describing import describe


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _codes(report: dict) -> list[str]:
    return [p["code"] for p in report["problems"]]


def _verify(folder: Path) -> tuple[dict, int]:
    return artifactset_verify_file(folder, describe)


def _edit(folder: Path, change) -> None:
    document = _json(folder / "manifest.json")
    change(document)
    write_manifest(folder, document)


def test_registry_and_profiles_are_the_contract() -> None:
    assert _json(CONTRACTS / "artifact-kind-registry.json") == yaml.safe_load(
        (CONTRACTS / "artifact-kind-registry.yaml").read_text(encoding="utf-8")
    )
    kinds = load_registry()
    schema = _json(CONTRACTS / "artifact-validation-profile.schema.json")
    for path in (CONTRACTS / "profiles").glob("*.json"):
        jsonschema.validate(_json(path), schema)
    profiles = load_profiles(kinds)
    assert {"AVP-COG-1", "AVP-MASK-1", "AVP-JSON-1", "AVP-PREVIEW-1"} <= set(profiles)
    assert all(any(v.severity == "HARD" for v in p.validators) for p in profiles.values())


def test_an_intact_set_verifies(bundle: Path) -> None:
    report, code = _verify(bundle)
    assert code == 0 and report["ok"] and report["artifacts"] == 4
    document = _json(bundle / "manifest.json")
    jsonschema.validate(document, _json(CONTRACTS / "artifact-set-manifest.schema.json"))
    assert report["root_digest"] == ast.root_digest(document) == document["root_digest"]
    # The root digest does not depend on the order of the descriptors.
    shuffled = {**document, "artifacts": list(reversed(document["artifacts"]))}
    assert ast.root_digest(shuffled) == document["root_digest"]


def test_tampered_bytes_and_files_are_caught(bundle: Path) -> None:
    cog = bundle / "results/georef.tif"
    data = bytearray(cog.read_bytes())
    data[-1] ^= 0xFF
    cog.write_bytes(bytes(data))
    (bundle / "reports/sgv.json").write_text('{"verdict":"accepted"} ', encoding="utf-8")
    (bundle / "extra.txt").write_text("x", encoding="utf-8")
    (bundle / "previews/mask.png").unlink()
    report, code = _verify(bundle)
    assert code == 3
    assert sorted(_codes(report)) == sorted(
        ["HASH_MISMATCH", "SIZE_MISMATCH", "HASH_MISMATCH", "MANIFEST_INVALID"]
    )
    assert any("extra.txt" in p["message"] for p in report["problems"])


def test_an_edited_manifest_is_caught(bundle: Path) -> None:
    document = _json(bundle / "manifest.json")
    document["producer"]["version"] = "9.9.9"  # without sealing again
    (bundle / "manifest.json").write_text(json.dumps(document), encoding="utf-8")
    report, code = _verify(bundle)
    assert code == 3 and _codes(report) == ["MANIFEST_INVALID"]


def test_declared_geospatial_metadata_must_be_the_files(bundle: Path) -> None:
    def wrong(document: dict) -> None:
        document["artifacts"][0]["geospatial"]["crs"] = "EPSG:31983"
        document["artifacts"][1]["geospatial"]["crs"] = "EPSG:4674"  # the mask has none

    _edit(bundle, wrong)
    report, code = _verify(bundle)
    assert code == 3 and _codes(report) == ["GEOSPATIAL_METADATA_MISMATCH"] * 2


def test_paths_never_leave_the_set(bundle: Path, tmp_path: Path) -> None:
    for unsafe in (
        "../fora.tif",
        "/abs.tif",
        "a//b.tif",
        "a\\b.tif",
        "CON.tif",
        "manifest.json",
        "dir /x.tif",
        "é.tif",
    ):
        with pytest.raises(ast.ArtifactSetError) as caught:
            ast.safe_relative(unsafe)
        assert caught.value.code == "PATH_UNSAFE"
    outside = tmp_path / "fora.json"
    outside.write_text('{"verdict":"accepted"}', encoding="utf-8")
    (bundle / "reports/sgv.json").unlink()
    os.symlink(outside, bundle / "reports/sgv.json")
    report, code = _verify(bundle)
    assert code == 3 and "PATH_UNSAFE" in _codes(report)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda d: d.update(schema_version="1.0.0"), "UNSUPPORTED_MANIFEST_VERSION"),
        (lambda d: d["artifacts"][2].update(artifact_kind="NOVO_KIND"), "ARTIFACT_KIND_UNKNOWN"),
        (lambda d: d["artifacts"][2].update(artifact_kind="VECTOR_GPKG"), "ARTIFACT_KIND_UNKNOWN"),
        (lambda d: d["artifacts"][2].update(media_type="text/plain"), "MEDIA_TYPE_MISMATCH"),
        (
            lambda d: d["artifacts"][3].update(relative_path="previews/mask.jpg"),
            "MEDIA_TYPE_MISMATCH",
        ),
        (
            lambda d: d["artifacts"][0].update(validation_profile_id="AVP-MASK-1"),
            "VALIDATION_HARD_FAIL",
        ),
        (lambda d: d["artifacts"][1].update(role="PRIMARY"), "MANIFEST_INVALID"),
        (lambda d: d["artifacts"][1].update(artifact_id=IDS["cog"]), "MANIFEST_INVALID"),
        (
            lambda d: d["artifacts"][1].update(
                relative_path="RESULTS/georef.tif",
                artifact_kind="COG_RASTER",
                media_type="image/tiff; application=geotiff; profile=cloud-optimized",
                validation_profile_id="AVP-COG-1",
                role="SUPPORTING",
            ),
            "MANIFEST_INVALID",
        ),
        (lambda d: d["artifacts"][0].update(geospatial=None), "MANIFEST_INVALID"),
        (
            lambda d: d["artifacts"][0].update(
                lineage_inputs=["33333333-3333-4333-8333-333333333333"]
            ),
            "MANIFEST_INVALID",
        ),
        (lambda d: d["artifacts"][1].update(lineage_inputs=[IDS["png"]]), "LINEAGE_CYCLE"),
        (
            lambda d: d["lineage"].update(parent_artifact_set_ids=[d["artifact_set_id"]]),
            "LINEAGE_CYCLE",
        ),
        (lambda d: d.update(created_at="2026-12-08"), "MANIFEST_INVALID"),
        (lambda d: d.update(extra=1), "MANIFEST_INVALID"),
    ],
)
def test_the_contract_refuses_what_it_does_not_allow(bundle: Path, change, code: str) -> None:
    document = copy.deepcopy(_json(bundle / "manifest.json"))
    change(document)
    kinds = load_registry()
    with pytest.raises(ast.ArtifactSetError) as caught:
        ast.parse_manifest(ast.sealed(document), kinds, set(load_profiles(kinds)))
    assert caught.value.code == code


def test_the_cli_verifies(bundle: Path) -> None:
    out = io.StringIO()
    err = io.StringIO()
    code = main.main(["ops", "artifactset-verify", str(bundle)], {}, out, err)
    assert code == 0, (out.getvalue(), err.getvalue())
    assert json.loads(out.getvalue())["ok"] is True
    (bundle / "reports/sgv.json").write_text("{}", encoding="utf-8")
    out = io.StringIO()
    assert main.main(["ops", "artifactset-verify", str(bundle)], {}, out, io.StringIO()) == 3
    assert (
        main.main(
            ["ops", "artifactset-verify", str(bundle / "nada")], {}, io.StringIO(), io.StringIO()
        )
        == 1
    )
