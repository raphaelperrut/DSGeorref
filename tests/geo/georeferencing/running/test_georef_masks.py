"""EPIC-045 Lote 2: the analysis masks of a corpus (`ops georef-masks`) and the matching
only on terrain (`ops georef-run --masks`)."""

import hashlib
import json
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest
import rasterio
from conftest import POSITIVE, matching_profile, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.provenancing import _inputs
from dsgeorref_geo.contexts.geometric_quality.domain import corpus
from dsgeorref_geo.contexts.georeferencing.adapters.masking import building
from dsgeorref_geo.contexts.georeferencing.domain import masking as mk
from rasterio.errors import NotGeoreferencedWarning

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
MASKS = ROOT / "contracts/contexts/georeferencing/geo/mascara-analitica"
PROFILE = MASKS / "examples/mask-profile.example.json"
TARGET = "faixa-a-alvo-1"
OTHER = "faixa-a-par-2"


def _masks(manifest: Path, root: Path, out: Path, *extra: str) -> tuple[int, dict]:
    argv = [str(manifest), "--mask-profile", str(PROFILE), "--out", str(out)]
    return run(*argv, "--root", str(root), *extra, command="georef-masks")


def _georef(tmp_path: Path, manifest: Path, root: Path, masks: Path, *pairs: str):
    argv = [str(manifest), "--profile", str(matching_profile(tmp_path))]
    argv += ["--out", str(tmp_path / "saida"), "--root", str(root), "--masks", str(masks)]
    for pair in pairs:
        argv += ["--pair", pair]
    return run(*argv)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _left_out(folder: Path, share: float) -> None:
    """Rewrite the target's mask so the left `share` of the photo is empty border, and
    register it in masks.json as georef-masks would."""
    mask = folder / TARGET
    document = json.loads((mask / "analysis-mask.json").read_text(encoding="utf-8"))
    width, height = document["photo"]["width"], document["photo"]["height"]
    classes = np.zeros((height, width), np.uint8)
    classes[:, : int(width * share)] = mk.EMPTY
    shutil.rmtree(mask)
    mask.mkdir()
    building.write_classes(mask / "analysis-mask.tif", classes, (width, height))
    profile = mk.parse_mask_profile(json.loads(PROFILE.read_text(encoding="utf-8")))
    raster = {"name": "analysis-mask.tif", "sha256": _sha(mask / "analysis-mask.tif")}
    rebuilt = mk.mask_document(document["photo"], profile, (1.0, 254.0), classes, 1.0, raster)
    (mask / "analysis-mask.json").write_text(json.dumps(rebuilt), encoding="utf-8")
    summary = json.loads((folder / "masks.json").read_text(encoding="utf-8"))
    for row in summary["targets"]:
        if row["asset_id"] == TARGET:
            row.update(sha256=_sha(mask / "analysis-mask.json"), areas=rebuilt["areas"])
    (folder / "masks.json").write_text(json.dumps(summary), encoding="utf-8")


def test_masks_once_per_target_and_reused(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    out = tmp_path / "mascaras"
    code, summary = _masks(manifest, root, out, "--pair", POSITIVE, "--pair", OTHER)
    assert code == 0 and summary["built"] == 2 and summary["problems"] == 0
    assert [row["asset_id"] for row in summary["targets"]] == [TARGET, "faixa-a-alvo-2"]
    for row in summary["targets"]:
        document = json.loads((out / row["asset_id"] / "analysis-mask.json").read_text())
        assert document["algorithm"] == mk.ALGORITHM
        assert row["sha256"] == _sha(out / row["asset_id"] / "analysis-mask.json")
    assert json.loads((out / "masks.json").read_text(encoding="utf-8")) == summary
    again, second = _masks(manifest, root, out, "--pair", POSITIVE)
    assert again == 0 and second["reused"] == 1 and second["built"] == 0


def test_one_photo_apart_never_stops_the_others(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    (root / "alvos/faixa-a-alvo-2.tif").write_bytes(b"outro conteudo")
    out = tmp_path / "mascaras"
    code, summary = _masks(manifest, root, out, "--pair", POSITIVE, "--pair", OTHER)
    assert code == 3 and summary["built"] == 1 and summary["problems"] == 1
    assert "SHA-256" in summary["targets"][1]["problem"]
    assert (out / TARGET / "analysis-mask.json").exists()
    assert not (out / "faixa-a-alvo-2").exists()
    strict = json.loads(PROFILE.read_text(encoding="utf-8"))
    strict["profile_version"] = "9.0.0"
    other = tmp_path / "outro.json"
    other.write_text(json.dumps(strict), encoding="utf-8")
    argv = [str(manifest), "--mask-profile", str(other), "--out", str(out), "--root", str(root)]
    code, summary = run(*argv, "--pair", POSITIVE, command="georef-masks")
    assert code == 3 and "outro perfil" in summary["targets"][0]["problem"]


def test_the_run_matches_only_on_terrain(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    masks = tmp_path / "mascaras"
    assert _masks(manifest, root, masks, "--pair", POSITIVE)[0] == 0
    _left_out(masks, 0.5)
    code, summary = _georef(tmp_path, manifest, root, masks, POSITIVE)
    assert code == 0 and summary["target_mask"] == "analysis_mask"
    assert summary["masks_sha256"] == _sha(masks / "masks.json")
    steps = [s["step"] for s in summary["runner"]["preprocessing"]]
    assert "target_analysis_mask" in steps and "target_border" not in steps
    row = summary["pairs"][0]
    assert row["status"] == "estimated"
    assert row["mask"] == {
        "sha256": _sha(masks / TARGET / "analysis-mask.json"),
        "terrain": pytest.approx(0.5, abs=0.01),
    }
    candidate = json.loads((tmp_path / "saida" / f"{POSITIVE}.json").read_text())
    width = candidate["target"]["width"]
    columns = [x for x, _ in candidate["inliers"]["target_px"]]
    assert columns and min(columns) >= 0.5 * width  # no feature on the masked half


def test_a_target_without_its_mask_is_a_problem_for_that_pair(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    masks = tmp_path / "mascaras"
    assert _masks(manifest, root, masks, "--pair", POSITIVE)[0] == 0
    code, summary = _georef(tmp_path, manifest, root, masks, POSITIVE, OTHER)
    assert code == 3 and summary["estimated"] == 1
    assert "sem máscara" in summary["pairs"][1]["problem"]
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(masks / TARGET / "analysis-mask.tif", "r+") as dst,
    ):
        dst.write(np.ones((1, dst.height, dst.width), np.uint8))
    code, summary = _georef(tmp_path, manifest, root, masks, POSITIVE)
    assert code == 3 and "raster de classes" in summary["pairs"][0]["problem"]
    code, summary = _georef(tmp_path, manifest, root, tmp_path / "nada", POSITIVE)
    assert code == 1


def test_the_mask_enters_the_provenance(corpus) -> None:
    manifest_path, _ = corpus
    manifest = corpus_manifest(manifest_path)
    mask = {"sha256": "a" * 64, "terrain": 0.9}
    run_doc = {"window_source": "manifest", "pairs": [{"pair_id": POSITIVE, "mask": mask}]}
    roles = {i["role"]: i for i in _inputs(manifest, POSITIVE, run_doc)}
    assert roles["analysis_mask"]["sha256"] == "a" * 64
    assert roles["analysis_mask"]["origin"]["kind"] == "external"
    plain = {"window_source": "manifest", "pairs": [{"pair_id": POSITIVE}]}
    assert "analysis_mask" not in {i["role"] for i in _inputs(manifest, POSITIVE, plain)}


def corpus_manifest(path: Path) -> corpus.Manifest:
    return corpus.validate(corpus.parse(json.loads(path.read_text(encoding="utf-8"))))


def test_a_corrected_target_is_used_kept_and_traced(tmp_path: Path, corpus) -> None:
    """EPIC-045 Lote 3: ops mask-correct --target points masks.json to the new version;
    building again keeps it; the run and the provenance name the correction."""
    manifest, root = corpus
    masks = tmp_path / "mascaras"
    assert _masks(manifest, root, masks, "--pair", POSITIVE)[0] == 0
    first = json.loads((masks / "masks.json").read_text(encoding="utf-8"))["targets"][0]
    correction = json.loads((MASKS / "examples/mask-correction.example.json").read_text())
    correction.update(
        parent_sha256=first["sha256"],
        polygons=[{"class": "empty_border", "points": [[0, 0], [600, 0], [600, 1100], [0, 1100]]}],
    )
    path = tmp_path / "correcao.json"
    path.write_text(json.dumps(correction), encoding="utf-8")
    argv = [str(masks), "--target", TARGET, "--correction", str(path)]
    code, report = run(*argv, command="mask-correct")
    assert code == 0 and report["version"] == 2 and report["folder"] == f"{TARGET}/v2"
    row = json.loads((masks / "masks.json").read_text(encoding="utf-8"))["targets"][0]
    assert row["status"] == "corrected" and row["history"] == [first["sha256"]]
    assert (masks / TARGET / "analysis-mask.json").exists()  # version 1 stays
    # Building again never undoes the correction.
    code, summary = _masks(manifest, root, masks, "--pair", POSITIVE)
    assert code == 0 and summary["corrected"] == 1 and summary["targets"][0] == row
    # The run looks only on the corrected terrain and names the correction.
    code, summary = _georef(tmp_path, manifest, root, masks, POSITIVE)
    assert code == 0
    used = summary["pairs"][0]["mask"]
    assert used["sha256"] == row["sha256"] and used["parent_sha256"] == first["sha256"]
    assert used["corrections"] == [_sha(path)]
    candidate = json.loads((tmp_path / "saida" / f"{POSITIVE}.json").read_text())
    assert summary["estimated"] == 1
    assert min(x for x, _ in candidate["inliers"]["target_px"]) >= 600
    manifest_doc = corpus_manifest(manifest)
    run_doc = json.loads((tmp_path / "saida" / "run.json").read_text(encoding="utf-8"))
    roles = [i["role"] for i in _inputs(manifest_doc, POSITIVE, run_doc)]
    assert roles.count("analysis_mask") == 1 and roles.count("mask_correction") == 1
    # A correction of an old version is refused: it must name the current one.
    code, report = run(*argv, command="mask-correct")
    assert code == 3 and "parent_sha256" in report["problems"][0]
