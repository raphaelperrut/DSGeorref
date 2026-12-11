"""EPIC-050 Lote 4: `ops georef-verify --masks` with an SGV profile 2.1.0 whose useful area
is the terrain of each photo's analysis mask (decision of the Owner in EPIC-045), instead
of the fixed border band."""

import json
from pathlib import Path

import jsonschema
import pytest
from conftest import POSITIVE, ROOT, build_corpus, matching_profile, run
from test_georef_masks import TARGET, _left_out, _masks

SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
BAND = SGV / "examples/sgv-profile.example.json"
MASK = SGV / "examples/sgv-profile-mascara.example.json"
VERDICT = json.loads(
    (ROOT / "contracts/domain/sgv-verdict.schema.json").read_text(encoding="utf-8")
)


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory, pair):
    base = tmp_path_factory.mktemp("sgv-mascara")
    manifest, root = build_corpus(base, pair)
    assert _masks(manifest, root, base / "mascaras", "--pair", POSITIVE)[0] == 0
    out = base / "candidatos"
    args = [str(manifest), "--profile", str(matching_profile(base)), "--out", str(out)]
    assert run(*args, "--root", str(root), "--pair", POSITIVE)[0] == 0
    return base, manifest, root, out


def verify(ran, out: Path, profile: Path, masks: Path | None):
    _base, manifest, root, candidates = ran
    args = [str(manifest), "--candidates", str(candidates), "--sgv-profile", str(profile)]
    args += ["--out", str(out), "--root", str(root)]
    if masks is not None:
        args += ["--masks", str(masks)]
    return run(*args, command="georef-verify")


def _verdict(folder: Path) -> dict:
    return json.loads((folder / f"{POSITIVE}.json").read_text(encoding="utf-8"))


def test_the_mask_profile_measures_on_the_terrain(tmp_path: Path, ran) -> None:
    masks = ran[0] / "mascaras"
    code, summary = verify(ran, tmp_path / "v", MASK, masks)
    assert code == 0 and summary["useful_area"] == "analysis_mask" and summary["masks_sha256"]
    mask_sha = json.loads((masks / "masks.json").read_text(encoding="utf-8"))["targets"][0][
        "sha256"
    ]
    assert summary["pairs"][0]["mask_sha256"] == mask_sha
    jsonschema.validate(_verdict(tmp_path / "v"), VERDICT)
    band = verify(ran, tmp_path / "b", BAND, None)[1]
    assert band["useful_area"] == "border_band" and band["masks_sha256"] is None
    assert "mask_sha256" not in band["pairs"][0]


def test_a_smaller_terrain_changes_what_is_measured(tmp_path: Path, ran) -> None:
    """With the left 40% of the photo out of the terrain, coverage is measured on the rest:
    the metrics, and the evidence digest, are not those of the full photo."""
    import shutil

    whole = verify(ran, tmp_path / "inteira", MASK, ran[0] / "mascaras")
    masks = Path(shutil.copytree(ran[0] / "mascaras", tmp_path / "mascaras"))
    _left_out(masks, 0.4)
    part = verify(ran, tmp_path / "parte", MASK, masks)
    assert whole[0] == part[0] == 0
    a, b = _verdict(tmp_path / "inteira"), _verdict(tmp_path / "parte")
    assert a["metrics"]["coverage_hull"] != b["metrics"]["coverage_hull"]
    assert a["evidence_digest"] != b["evidence_digest"]
    assert TARGET in {p.name for p in masks.iterdir()}


def test_profile_and_masks_go_together(tmp_path: Path, ran) -> None:
    masks = ran[0] / "mascaras"
    assert verify(ran, tmp_path / "a", MASK, None)[0] == 1  # mask profile without masks
    assert verify(ran, tmp_path / "b", BAND, masks)[0] == 1  # band profile with masks


def test_a_target_without_its_mask_is_a_problem(tmp_path: Path, ran) -> None:
    empty = tmp_path / "sem"
    empty.mkdir()
    summary = json.loads((ran[0] / "mascaras" / "masks.json").read_text(encoding="utf-8"))
    summary["targets"] = []
    (empty / "masks.json").write_text(json.dumps(summary), encoding="utf-8")
    code, report = verify(ran, tmp_path / "v", MASK, empty)
    assert code == 3 and "sem máscara" in report["pairs"][0]["problem"]
