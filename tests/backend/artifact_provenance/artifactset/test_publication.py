"""EPIC-046 Lote 2: atomic publication of an ArtifactSet (REQ-ART-003, REQ-RAS-005).

A set is public only whole: staged on the same filesystem, fsynced, checked by every HARD
validator of its profiles and by the SGV gate, sealed, verified, recorded and renamed in
one step, then read-only. Whatever fails, nothing half published is ever seen."""

import io
import json
import shutil
import stat
import uuid
import warnings
from pathlib import Path

import cv2
import numpy as np
import pytest
import rasterio
from conftest import _cog
from dsgeorref.contexts.artifact_provenance.adapters.artifactset import publishing
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.commands import (
    artifactset_verify_file,
)
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.loading import (
    CONTRACTS,
    load_profiles,
    load_registry,
)
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.ports import load_ports
from dsgeorref.contexts.artifact_provenance.adapters.artifactset.recovering import recover
from dsgeorref.contexts.artifact_provenance.domain import artifactset as ast
from dsgeorref.contexts.operator_experience.adapters.cli import main
from rasterio.errors import NotGeoreferencedWarning

ROOT = CONTRACTS.parents[1]
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
VERDICT = SGV / "examples/sgv-verdict.example.json"
PHOTO, CANDIDATE = "33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444"
STEPS = ("copy", "fsync", "describe", "validate", "manifest", "verify", "record", "rename")
TIFF = "image/tiff; application=geotiff"


class Crash(BaseException):
    """The publisher's process dies: no handler of its own runs."""


def _mask(path: Path, value: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.zeros((1, 30, 40), np.uint8)
    data[0, :5] = value
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(
            path, "w", driver="GTiff", width=40, height=30, count=1, dtype="uint8"
        ) as dst,
    ):
        dst.write(data)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "origem"
    _cog(folder / "georef.tif")
    _mask(folder / "mascara/analysis-mask.tif")
    cv2.imwrite(str(folder / "preview.png"), np.zeros((8, 8, 3), np.uint8))
    shutil.copy(VERDICT, folder / "sgv.json")
    return folder


def _support() -> dict:
    return json.loads(
        (CONTRACTS / "examples/artifact-publication-request.example.json").read_text()
    )


def _result() -> dict:
    sha = json.loads(VERDICT.read_text())["candidate_sha256"]
    request = _support()
    request["inputs"] = [
        {"artifact_id": PHOTO, "sha256": "a" * 64},
        {"artifact_id": CANDIDATE, "sha256": sha},
    ]
    request["artifacts"] = [
        {"source": "georef.tif", "relative_path": "results/georef.tif",
         "artifact_kind": "COG_RASTER", "logical_name": "georef", "role": "PRIMARY",
         "media_type": f"{TIFF}; profile=cloud-optimized", "lineage_inputs": [PHOTO, CANDIDATE]},
        {"source": "sgv.json", "relative_path": "reports/sgv.json", "artifact_kind": "SGV_REPORT",
         "logical_name": "sgv", "media_type": "application/json", "role": "EVIDENCE",
         "lineage_inputs": [CANDIDATE], "properties": {"schema": "sgv-verdict/2.0.0"}},
    ]  # fmt: skip
    return request


def _registry() -> tuple:
    kinds = load_registry()
    return kinds, load_profiles(kinds)


def _publish(request: dict, source: Path, root: Path, **kw) -> dict:
    return publishing.publish(request, source, root, load_ports(), _registry(), **kw)


def _sets(root: Path) -> list[Path]:
    return [p for p in root.iterdir() if not p.name.startswith(".")] if root.exists() else []


def _refused(request: dict, source: Path, root: Path) -> ast.ArtifactSetError:
    before = _sets(root)
    failed = set((root / ".failed").iterdir()) if (root / ".failed").exists() else set()
    with pytest.raises(ast.ArtifactSetError) as caught:
        _publish(request, source, root)
    assert _sets(root) == before  # nothing half published
    (new,) = set((root / ".failed").iterdir()) - failed
    record = json.loads((new / "publication-record.json").read_text())
    assert (
        record["status"] == "FAILED"
        and record["fsync_evidence"]["error"]["code"] == caught.value.code
    )
    assert not any((root / ".staging").glob("*/"))
    return caught.value


def test_atomic_artifactset_publication_failure_recovery(source: Path, tmp_path: Path) -> None:
    """REQ-ART-003 canonical test (filesystem side; the catalog keeps its own)."""
    root = tmp_path / "publicados"
    # A crash at any step before the rename leaves no set, only a staging recovery sends
    # whole to .failed.
    for step in STEPS:

        def die(at: str, step: str = step) -> None:
            if at == step:
                raise Crash(step)

        with pytest.raises(Crash):
            _publish(_result(), source, root, fault=die)
        assert _sets(root) == [], step
        report = recover(root, _registry(), load_ports().describe, publishing.now)
        assert len(report["abandoned"]) == 1 and report["ok"], step
    assert len(list((root / ".failed").iterdir())) == len(STEPS)
    record = json.loads(
        next((root / ".failed").iterdir()).joinpath("publication-record.json").read_text()
    )
    assert (
        record["status"] == "FAILED"
        and record["fsync_evidence"]["error"]["code"] == "STAGING_FAILED"
    )
    # A crash after the rename leaves a whole set, still writable: recovery verifies it and
    # makes it read-only, without touching a byte.
    with pytest.raises(Crash):
        _publish(
            _result(),
            source,
            root,
            fault=lambda at: (_ for _ in ()).throw(Crash()) if at == "readonly" else None,
        )
    (published,) = _sets(root)
    before = {p.name: p.read_bytes() for p in published.rglob("*") if p.is_file()}
    report = recover(root, _registry(), load_ports().describe, publishing.now)
    assert report["reconciled"] == [published.name]
    assert all(not p.stat().st_mode & 0o222 for p in [published, *published.rglob("*")])
    assert {p.name: p.read_bytes() for p in published.rglob("*") if p.is_file()} == before
    # Published only after the SGV: a result without its report, or with the report of
    # another candidate, is refused whole.
    no_sgv = _result()
    no_sgv["artifacts"] = no_sgv["artifacts"][:1]
    assert _refused(no_sgv, source, root).code == "ARTIFACT_NOT_AUTHORIZED"
    other = _result()
    other["inputs"][1]["sha256"] = "b" * 64
    assert _refused(other, source, root).code == "ARTIFACT_NOT_AUTHORIZED"
    # And then a whole publication goes through: verified, recorded, read-only.
    report = _publish(_result(), source, root)
    final = root / report["artifact_set_id"]
    assert artifactset_verify_file(final, load_ports().describe)[1] == 0
    record = json.loads((final / "publication-record.json").read_text())
    assert (
        record["status"] == "PUBLISHED" and record["manifest_sha256"] == report["manifest_sha256"]
    )
    assert stat.S_IMODE(final.stat().st_mode) == 0o555
    assert not any((root / ".staging").iterdir())


def test_cog_grid_metadata_overviews_validity_roundtrip_and_atomic_publication(
    source: Path, tmp_path: Path
) -> None:
    """REQ-RAS-005 canonical test: a COG is published only after its layout, overviews and
    metadata pass an independent reading of the staged bytes."""
    root = tmp_path / "publicados"
    report = _publish(_result(), source, root)
    manifest = json.loads((root / report["final"] / "manifest.json").read_text())
    cog = next(a for a in manifest["artifacts"] if a["artifact_kind"] == "COG_RASTER")
    assert cog["geospatial"]["crs"] == "EPSG:4674" and cog["geospatial"]["shape"] == [256, 256]
    assert cog["geospatial"]["resolution"] == pytest.approx([0.0001, 0.0001])
    # A declared grid the file contradicts is refused: the round-trip, not the producer, wins.
    wrong = _result()
    wrong["artifacts"][0]["geospatial"] = {**cog["geospatial"], "crs": "EPSG:31983"}
    assert "raster.geospatial_roundtrip" in _refused(wrong, source, root).message
    # A plain striped GeoTIFF is not a COG, whatever it is called.
    with rasterio.open(source / "georef.tif") as src:
        profile = {**src.profile, "driver": "GTiff", "tiled": False}
        profile.pop("blockxsize", None), profile.pop("blockysize", None)
        data = src.read()
    with rasterio.open(source / "plano.tif", "w", **profile) as dst:
        dst.write(data)
    striped = _result()
    striped["artifacts"][0]["source"] = "plano.tif"
    assert "cog.layout" in _refused(striped, source, root).message


def test_hard_validators_and_the_gate_refuse_whole(source: Path, tmp_path: Path) -> None:
    root = tmp_path / "publicados"
    report = _publish(_support(), source, root)  # support: no SGV needed
    assert report["ok"] and report["artifacts"] == 2
    _mask(source / "mascara/analysis-mask.tif".replace("analysis", "outra"), value=7)
    bad = _support()
    bad["artifacts"][0]["source"] = "mascara/outra-mask.tif"
    assert "mask.semantic_values" in _refused(bad, source, root).message
    blind = _support()
    blind["artifacts"][1]["lineage_inputs"] = []
    assert "preview.declares_source" in _refused(blind, source, root).message
    unknown = _result()
    unknown["artifacts"][1]["properties"] = {}
    assert "json.schema" in _refused(unknown, source, root).message
    # A verdict that is not the SGV's own reading of its gates is no authorization.
    forged = json.loads(VERDICT.read_text())
    forged["verdict"] = "accepted"
    (source / "sgv.json").write_text(json.dumps(forged), encoding="utf-8")
    assert _refused(_result(), source, root).code == "VALIDATION_HARD_FAIL"


def test_the_gate_itself() -> None:
    primary = {"role": "PRIMARY", "artifact_kind": "COG_RASTER", "lineage_inputs": [CANDIDATE]}
    inputs = [{"artifact_id": CANDIDATE, "sha256": "c" * 64}]
    ast.sgv_gate([primary], inputs, {"r": {"verdict": "accepted", "candidate_sha256": "c" * 64}})
    for verdicts in ({}, {"r": {"verdict": "rejected", "candidate_sha256": "c" * 64}}):
        with pytest.raises(ast.ArtifactSetError) as caught:
            ast.sgv_gate([primary], inputs, verdicts)
        assert caught.value.code == "ARTIFACT_NOT_AUTHORIZED"
    ast.sgv_gate([{**primary, "role": "EVIDENCE"}], inputs, {})  # support: no gate


def test_a_set_never_overwrites_another(source: Path, tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "publicados"
    first = _publish(_support(), source, root)["artifact_set_id"]
    ids = iter([first, *(str(uuid.uuid4()) for _ in range(9))])
    monkeypatch.setattr(publishing, "new_id", lambda: next(ids))
    error = _refused(_support(), source, root)
    assert error.code == "PUBLICATION_CONFLICT", error.message


def test_the_cli_publishes_and_recovers(source: Path, tmp_path: Path) -> None:
    root, request = tmp_path / "publicados", tmp_path / "pedido.json"
    request.write_text(json.dumps(_support()), encoding="utf-8")
    out = io.StringIO()
    argv = [
        "ops",
        "artifactset-publish",
        str(source),
        "--request",
        str(request),
        "--root",
        str(root),
    ]
    assert main.main(argv, {}, out, io.StringIO()) == 0
    final = root / json.loads(out.getvalue())["artifact_set_id"]
    assert (
        main.main(["ops", "artifactset-verify", str(final)], {}, io.StringIO(), io.StringIO()) == 0
    )
    assert (
        main.main(["ops", "artifactset-recover", str(root)], {}, io.StringIO(), io.StringIO()) == 0
    )
    request.write_text("{}", encoding="utf-8")
    assert main.main(argv, {}, io.StringIO(), io.StringIO()) == 1
