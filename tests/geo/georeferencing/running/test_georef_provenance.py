"""EPIC-026 Lote 3: the provenance of a georef-run (REQ-ART-001, REQ-AI-005), written by
`ops georef-provenance` and checked at once by the BC-013 lineage check."""

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
from conftest import NEGATIVE, POSITIVE, ROOT, build_corpus, matching_profile, run
from dsgeorref.contexts.artifact_provenance.adapters.provenance.checking import check_folder
from dsgeorref.contexts.artifact_provenance.domain import provenance as prov

SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
CONTRACT = ROOT / "contracts/contexts/artifact_provenance/dat/proveniencia-e-lineage-de-artefatos"
SCHEMA = json.loads((CONTRACT / "provenance.schema.json").read_text(encoding="utf-8"))
CHECKER = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory, pair) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("proveniencia")
    manifest, root = build_corpus(base, pair)
    candidates, verdicts = base / "candidatos", base / "vereditos"
    args = [
        str(manifest),
        "--profile",
        str(matching_profile(base)),
        "--out",
        str(candidates),
        "--root",
        str(root),
        "--pair",
        POSITIVE,
        "--pair",
        NEGATIVE,
    ]
    assert run(*args)[0] == 0
    verify = [
        str(manifest),
        "--candidates",
        str(candidates),
        "--sgv-profile",
        str(SGV / "examples/sgv-profile.example.json"),
        "--out",
        str(verdicts),
        "--root",
        str(root),
    ]
    assert run(*verify, command="georef-verify")[0] == 0
    return {"manifest": manifest, "candidates": candidates, "verdicts": verdicts}


def emit(ran: dict[str, Path], out: Path, *extra: str) -> tuple[int, dict]:
    args = [
        str(ran["manifest"]),
        "--candidates",
        str(ran["candidates"]),
        "--verdicts",
        str(ran["verdicts"]),
        "--out",
        str(out),
        *extra,
    ]
    return run(*args, command="georef-provenance")


def test_the_run_records_timing_and_the_classic_runner(ran) -> None:
    summary = json.loads((ran["candidates"] / "run.json").read_text(encoding="utf-8"))
    runner = summary["runner"]
    assert (runner["runner_id"], runner["kind"], runner["device"]["kind"], runner["precision"]) == (
        "dsgeorref-classico",
        "classic",
        "cpu",
        "fp32",
    )
    assert [s["step"] for s in runner["preprocessing"]][:2] == ["grayscale", "resample"]
    assert all(r["started_at"] <= r["ended_at"] for r in summary["pairs"])
    assert summary["search_sha256"] is None


def test_one_valid_document_per_pair_with_a_consistent_lineage(tmp_path: Path, ran) -> None:
    code, report = emit(ran, tmp_path, "--project", "teste")
    assert code == 0 and report["documents"] == 2 and report["lineage_problems"] == []
    for path in sorted((tmp_path / "provenance").glob("*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        CHECKER.validate(document)
        record = prov.parse_provenance(document)
        assert record.project == "teste" and record.runner.seed is not None
        assert [i.role for i in record.inputs] == ["target", "reference"]
        assert {p.kind for p in record.policies} == {"matching_profile", "sgv_profile"}
        assert record.verdict is not None
        pair = record.artifact_set_id.removeprefix("georef-manifest-")
        candidate = ran["candidates"] / f"{pair}.json"
        assert record.items[0].sha256 == hashlib.sha256(candidate.read_bytes()).hexdigest()
    assert check_folder(tmp_path / "provenance", tmp_path / "assets.json")[1] == 0


def test_a_verdict_of_another_candidate_is_refused(tmp_path: Path, ran) -> None:
    candidates = tmp_path / "candidatos"
    shutil.copytree(ran["candidates"], candidates)
    path = candidates / f"{POSITIVE}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["homography"][0][2] += 1.0
    path.write_text(json.dumps(document), encoding="utf-8")
    code, report = emit({**ran, "candidates": candidates}, tmp_path / "out")
    assert code == 3 and "outro candidato" in report["problems"][0]
    assert not (tmp_path / "out" / "provenance").exists()


def test_a_run_from_before_epic_026_is_refused(tmp_path: Path, ran) -> None:
    candidates = tmp_path / "candidatos"
    shutil.copytree(ran["candidates"], candidates)
    summary = json.loads((candidates / "run.json").read_text(encoding="utf-8"))
    del summary["runner"]
    (candidates / "run.json").write_text(json.dumps(summary), encoding="utf-8")
    code, report = emit({**ran, "candidates": candidates}, tmp_path / "out")
    assert code == 1 and "refaça o georef-run" in report["problems"][0]


def test_an_edited_artifact_breaks_nothing_silently(tmp_path: Path, ran) -> None:
    """The documents name the files by SHA-256: a later edit is visible against them."""
    emit(ran, tmp_path)
    document = json.loads(
        next((tmp_path / "provenance").glob("*.json")).read_text(encoding="utf-8")
    )
    item = document["artifact_set"]["items"][1]
    verdict = ran["verdicts"] / Path(item["name"]).name
    assert hashlib.sha256(verdict.read_bytes()).hexdigest() == item["sha256"]


def test_the_record_says_the_card_the_ai_library_and_the_program(monkeypatch) -> None:
    """EPIC-049: until then it said `cpu` whatever ran, and forgot the library of the AI."""
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import running
    from dsgeorref_geo.contexts.georeferencing.domain import homography

    folder = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/examples"
    name = "matching-profile-ia-loftr-0.1.0.example.json"
    profile = homography.parse_profile(json.loads((folder / name).read_text(encoding="utf-8")))
    use = homography.MatcherUse(
        "loftr", "1.0.0", "ia-loftr@1.0.0", "loftr-outdoor-onnx", "1.0.0", "4" * 64,
        "onnxruntime", "1.26.0+cuda", "BOUNDED_NONDETERMINISTIC",
    )  # fmt: skip
    external = SimpleNamespace(use=use, license="Apache-2.0", params={})
    monkeypatch.setenv("DSGEOREF_REVISION", "a" * 40)
    runner = running._runner(profile, True, external)
    assert runner["device"] == {"kind": "cuda", "name": None}
    assert runner["libraries"]["onnxruntime"] == "1.26.0+cuda"
    assert runner["libraries"]["dsgeorref"] == "a" * 40
    monkeypatch.setenv("DSGEOREF_REVISION", "fatal: not a git repository")
    external.use = replace(use, runtime_version="1.32.0")
    runner = running._runner(profile, True, external)
    assert runner["device"]["kind"] == "cpu" and "dsgeorref" not in runner["libraries"]
