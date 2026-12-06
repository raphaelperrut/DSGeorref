"""EPIC-023 Lote 4: `dsgeorref ops georef-run` over a corpus built from the synthetic pair."""

import copy
import hashlib
import io
import json
import shutil
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
GEOREF = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
CANDIDATE = json.loads((GEOREF / "homography-candidate.schema.json").read_text(encoding="utf-8"))
POSITIVE, NEGATIVE = "faixa-a-par-1", "faixa-b-negativo-facil"


def refuse(_env):
    raise AssertionError("ops georef-run opens no session")


def run(*argv: str, command: str = "georef-run") -> tuple[int, dict]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", command, *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=refuse
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


GRID = np.array([(x, y) for x in (150, 450, 750, 1050) for y in (140, 410, 690, 960)], float)


def _ground_truth(entry: dict, sha: dict, pair) -> bytes:
    """A gcp-set from the known geometry: the Owner's points, without marking error."""
    truth = pair.truth(GRID)
    document = {
        "schema_version": "1.0.0",
        "gcp_set_id": entry["gcp_set_id"],
        "target": {
            "asset_id": entry["target_asset_id"],
            "sha256": sha[entry["target_asset_id"]],
            "width": 1200,
            "height": 1100,
            "pixel_space": "column_row_from_top_left_corner",
        },
        "reference": {
            "asset_id": entry["reference_asset_id"],
            "sha256": sha[entry["reference_asset_id"]],
            "crs": "EPSG:32723",
            "axis_order": "easting_northing",
            "unit": "metre",
        },
        "method": "manual_homologous",
        "author_role": "owner",
        "created": "2026-12-06",
        "points": [
            {"point_id": i + 1, "target_px": list(GRID[i]), "reference_xy": list(truth[i])}
            for i in range(GRID.shape[0])
        ],
    }
    return json.dumps(document).encode()


@pytest.fixture
def corpus(tmp_path: Path, pair) -> tuple[Path, Path]:
    """The example manifest with every target a copy of the synthetic photo and every
    reference a copy of the synthetic GeoTIFF; each pair looks at the whole reference."""
    root = tmp_path / "corpus"
    document = json.loads(
        (CORPUS / "examples/corpus-manifest.example.json").read_text(encoding="utf-8")
    )
    for asset in document["assets"]:
        source = pair.target if asset["role"] == "target" else pair.reference
        path = root / asset["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
        data = path.read_bytes()
        asset.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
        if asset["role"] == "target":
            asset["gsd_m"] = 2.5
    for item in document["pairs"]:
        item["reference_window"] = {"crs": "EPSG:32723", "bounds": list(pair.bounds)}
    sha = {a["asset_id"]: a["sha256"] for a in document["assets"]}
    for entry in document["gcp_sets"]:
        data = _ground_truth(entry, sha, pair)
        path = root / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entry.update(sha256=hashlib.sha256(data).hexdigest(), points=GRID.shape[0])
    manifest = tmp_path / "manifesto.json"
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return manifest, root


def _profile(tmp_path: Path, **detection) -> Path:
    document = json.loads(
        (GEOREF / "examples/matching-profile.example.json").read_text(encoding="utf-8")
    )
    document["detection"].update(tile_px=512, tile_overlap_px=32, **detection)
    path = tmp_path / "perfil.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_runs_the_chosen_pairs_and_writes_valid_candidates(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    out = tmp_path / "saida"
    code, summary = run(
        str(manifest),
        "--profile",
        str(_profile(tmp_path)),
        "--out",
        str(out),
        "--root",
        str(root),
        "--pair",
        POSITIVE,
        "--pair",
        NEGATIVE,
    )
    assert code == 0 and summary["ok"] and summary["problems"] == 0
    assert [row["pair_id"] for row in summary["pairs"]] == [POSITIVE, NEGATIVE]
    assert summary["estimated"] == 2  # same synthetic images: both pairs match here
    for row in summary["pairs"]:
        document = json.loads((out / f"{row['pair_id']}.json").read_text(encoding="utf-8"))
        jsonschema.validate(document, CANDIDATE)
        assert document["candidate_id"] == row["pair_id"]
    assert json.loads((out / "run.json").read_text(encoding="utf-8")) == summary


def test_a_changed_file_is_a_problem_not_a_candidate(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    (root / "alvos/faixa-a-alvo-1.tif").write_bytes(b"outro conteudo")
    out = tmp_path / "saida"
    code, summary = run(
        str(manifest),
        "--profile",
        str(_profile(tmp_path)),
        "--out",
        str(out),
        "--root",
        str(root),
        "--pair",
        POSITIVE,
    )
    assert code == 3 and "SHA-256" in summary["pairs"][0]["problem"]
    assert not (out / f"{POSITIVE}.json").exists()


def test_a_pair_without_window_or_gsd_is_a_problem(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    document = json.loads(manifest.read_text(encoding="utf-8"))
    changed = copy.deepcopy(document)
    for item in changed["pairs"]:
        if item["pair_id"] == NEGATIVE:
            item.pop("reference_window")
    manifest.write_text(json.dumps(changed), encoding="utf-8")
    code, summary = run(
        str(manifest),
        "--profile",
        str(_profile(tmp_path)),
        "--out",
        str(tmp_path / "o"),
        "--root",
        str(root),
        "--pair",
        NEGATIVE,
    )
    assert code == 3 and "reference_window" in summary["pairs"][0]["problem"]


@pytest.mark.parametrize("case", ["profile", "pair", "root"])
def test_unusable_inputs_exit_1(tmp_path: Path, corpus, case: str) -> None:
    manifest, root = corpus
    profile = _profile(tmp_path)
    if case == "profile":
        profile.write_text('{"schema_version": "9.9.9"}', encoding="utf-8")
    args = [str(manifest), "--profile", str(profile), "--out", str(tmp_path / "o")]
    args += ["--root", str(root if case != "root" else tmp_path / "nao-existe")]
    args += ["--pair", "par-que-nao-existe" if case == "pair" else POSITIVE]
    code, summary = run(*args)
    assert code == 1 and summary["ok"] is False


def test_evaluation_measures_candidates_on_the_ground_truth(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    out = tmp_path / "saida"
    profile = str(_profile(tmp_path))
    run(
        str(manifest),
        "--profile",
        profile,
        "--out",
        str(out),
        "--root",
        str(root),
        "--pair",
        POSITIVE,
        "--pair",
        NEGATIVE,
    )
    code, report = run(
        str(manifest), "--candidates", str(out), "--root", str(root), command="georef-evaluate"
    )
    assert code == 0 and report["ok"] and report["problems"] == []
    positive = next(r for r in report["pairs"] if r["pair_id"] == POSITIVE)
    assert positive["status"] == "estimated" and positive["points"] == 16
    assert positive["rmse_m"] < 6.0 and positive["floor_rmse_m"] < 0.1  # exact truth
    negative = next(r for r in report["pairs"] if r["pair_id"] == NEGATIVE)
    assert negative["negative_class"] == "easy" and "rmse_m" not in negative
    summary = report["splits"]["development"]["summary"]
    assert summary["positives"] == 1 and summary["positives_estimated"] == 1
    assert report["splits"]["validation_protected"]["summary"]["negatives_estimated"] == 1
    assert "terrain=ondulado" in report["splits"]["development"]["strata"]


def test_evaluation_refuses_a_candidate_of_other_files(tmp_path: Path, corpus) -> None:
    manifest, root = corpus
    out = tmp_path / "saida"
    run(
        str(manifest),
        "--profile",
        str(_profile(tmp_path)),
        "--out",
        str(out),
        "--root",
        str(root),
        "--pair",
        POSITIVE,
    )
    path = out / f"{POSITIVE}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["target"]["sha256"] = "f" * 64
    path.write_text(json.dumps(document), encoding="utf-8")
    code, report = run(
        str(manifest), "--candidates", str(out), "--root", str(root), command="georef-evaluate"
    )
    assert code == 3 and "outros arquivos" in report["problems"][0]
    assert report["pairs"][0]["status"] == "missing"
