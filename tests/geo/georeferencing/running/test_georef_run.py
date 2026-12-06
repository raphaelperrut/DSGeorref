"""EPIC-023 Lote 4: `dsgeorref ops georef-run` over a corpus built from the synthetic pair."""

import copy
import hashlib
import io
import json
import shutil
from pathlib import Path

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CORPUS = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
GEOREF = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
CANDIDATE = json.loads((GEOREF / "homography-candidate.schema.json").read_text(encoding="utf-8"))
POSITIVE, NEGATIVE = "faixa-a-par-1", "faixa-b-negativo-facil"


def refuse(_env):
    raise AssertionError("ops georef-run opens no session")


def run(*argv: str) -> tuple[int, dict]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", "georef-run", *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err, session=refuse
    )
    return code, json.loads(out.getvalue()) if out.getvalue() else {}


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
