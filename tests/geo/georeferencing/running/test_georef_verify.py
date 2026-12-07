"""EPIC-024 Lote 4: `ops georef-verify` and `georef-evaluate --verdicts` over the
synthetic corpus, and the benchmark-result `ops corpus-gate` reads."""

import json
import shutil
from pathlib import Path

import jsonschema
import pytest
from conftest import CORPUS, NEGATIVE, POSITIVE, ROOT, build_corpus, matching_profile, run

SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
VERDICT = json.loads(
    (ROOT / "contracts/domain/sgv-verdict.schema.json").read_text(encoding="utf-8")
)
RESULT = json.loads((CORPUS / "benchmark-result.schema.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ran_once(tmp_path_factory: pytest.TempPathFactory, pair) -> tuple[Path, Path, Path]:
    """The pipeline runs once per module; manifest and corpus are only read."""
    base = tmp_path_factory.mktemp("rodada")
    manifest, root = build_corpus(base, pair)
    out = base / "candidatos"
    profile = str(matching_profile(base))
    args = [str(manifest), "--profile", profile, "--out", str(out), "--root", str(root)]
    assert run(*args, "--pair", POSITIVE, "--pair", NEGATIVE)[0] == 0
    return manifest, root, out


@pytest.fixture
def ran(tmp_path: Path, ran_once) -> tuple[Path, Path, Path]:
    """A private copy of the candidates: a test may change them."""
    manifest, root, candidates = ran_once
    return manifest, root, Path(shutil.copytree(candidates, tmp_path / "candidatos"))


def verify(manifest: Path, root: Path, candidates: Path, out: Path, profile: Path | None = None):
    sgv_profile = str(profile or SGV / "examples/sgv-profile.example.json")
    return run(
        str(manifest),
        "--candidates",
        str(candidates),
        "--sgv-profile",
        sgv_profile,
        "--out",
        str(out),
        "--root",
        str(root),
        command="georef-verify",
    )


def evaluate(manifest: Path, root: Path, candidates: Path, *extra: str):
    args = [str(manifest), "--candidates", str(candidates), "--root", str(root), *extra]
    return run(*args, command="georef-evaluate")


def test_every_candidate_gets_a_valid_verdict(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    out = tmp_path / "vereditos"
    code, summary = verify(manifest, root, candidates, out)
    assert code == 0 and summary["ok"] and summary["problems"] == 0
    assert summary["verifier_version"] == "1.0.0" and summary["run_profile"]["sha256"]
    for row in summary["pairs"]:
        document = json.loads((out / f"{row['pair_id']}.json").read_text(encoding="utf-8"))
        jsonschema.validate(document, VERDICT)
        assert document["candidate_id"] == row["pair_id"] and document["verdict"] == row["verdict"]
    # the synthetic "negative" is the very same images, a faithful match: the SGV accepts
    # it, and that is exactly what the promotion gate must count as a false accept
    assert [r["verdict"] for r in summary["pairs"]] == ["accepted", "accepted"]
    assert summary["negatives_accepted"] == 1
    assert json.loads((out / "verify.json").read_text(encoding="utf-8")) == summary


def test_a_stricter_profile_rejects_with_its_class(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    strict = json.loads((SGV / "examples/sgv-profile.example.json").read_text(encoding="utf-8"))
    strict["hard_limits"]["min_inliers"] = 100000
    path = tmp_path / "sgv-estrito.json"
    path.write_text(json.dumps(strict), encoding="utf-8")
    code, summary = verify(manifest, root, candidates, tmp_path / "v", path)
    assert code == 0 and summary["rejected"] == 2
    assert {r["failure_class"] for r in summary["pairs"]} == {"insufficient_evidence"}
    assert all(r["hard_gates_failed"] == ["min_inliers"] for r in summary["pairs"])


@pytest.mark.parametrize("case", ["same_folder", "profile", "root"])
def test_unusable_inputs_exit_1(tmp_path: Path, ran, case: str) -> None:
    manifest, root, candidates = ran
    profile = None
    if case == "profile":
        profile = tmp_path / "x.json"
        profile.write_text('{"schema_version": "9.9.9"}', encoding="utf-8")
    out = candidates if case == "same_folder" else tmp_path / "v"
    code, summary = verify(
        manifest, root if case != "root" else tmp_path / "nada", candidates, out, profile
    )
    assert code == 1 and summary["ok"] is False


def test_a_changed_candidate_is_a_problem(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    path = candidates / f"{POSITIVE}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["reference"]["sha256"] = "f" * 64
    path.write_text(json.dumps(document), encoding="utf-8")
    code, summary = verify(manifest, root, candidates, tmp_path / "v")
    assert code == 3 and "outros arquivos" in summary["pairs"][0]["problem"]
    assert not (tmp_path / "v" / f"{POSITIVE}.json").exists()


def test_evaluation_carries_the_verdicts(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    verify(manifest, root, candidates, tmp_path / "v")
    code, report = evaluate(manifest, root, candidates, "--verdicts", str(tmp_path / "v"))
    assert code == 0 and report["problems"] == []
    rows = {r["pair_id"]: r for r in report["pairs"]}
    assert rows[POSITIVE]["verdict"] == "accepted" and rows[POSITIVE]["rmse_m"] < 6.0
    assert report["splits"]["development"]["summary"]["positives_accepted"] == 1
    assert report["splits"]["validation_protected"]["summary"]["negatives_accepted"] == 1


def test_a_verdict_of_another_candidate_is_refused(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    verify(manifest, root, candidates, tmp_path / "v")
    path = candidates / f"{NEGATIVE}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["homography"][0][2] += 500.0  # the candidate changed after it was verified
    path.write_text(json.dumps(document), encoding="utf-8")
    code, report = evaluate(manifest, root, candidates, "--verdicts", str(tmp_path / "v"))
    assert code == 3 and "outro candidato" in report["problems"][0]
    assert "verdict" not in {r["pair_id"]: r for r in report["pairs"]}[NEGATIVE]


def test_verdicts_of_another_run_are_unusable(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    verify(manifest, root, candidates, tmp_path / "v")
    summary = json.loads((tmp_path / "v" / "verify.json").read_text(encoding="utf-8"))
    summary["run_profile"]["sha256"] = "0" * 64
    (tmp_path / "v" / "verify.json").write_text(json.dumps(summary), encoding="utf-8")
    code, report = evaluate(manifest, root, candidates, "--verdicts", str(tmp_path / "v"))
    assert code == 1 and "outra rodada" in report["problems"][0]


def test_the_benchmark_result_feeds_the_promotion_gate(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    verify(manifest, root, candidates, tmp_path / "v")
    result = tmp_path / "resultado.json"
    extra = ["--verdicts", str(tmp_path / "v"), "--result", str(result), "--split"]
    code, report = evaluate(manifest, root, candidates, *extra, "validation_protected")
    assert code == 0 and report["problems"] == []
    document = json.loads(result.read_text(encoding="utf-8"))
    jsonschema.validate(document, RESULT)
    assert document["outcomes"] == [{"pair_id": NEGATIVE, "verdict": "accepted"}]
    assert document["candidate"]["name"] == report["profile"]["profile_id"]
    profile = json.loads(
        (CORPUS / "examples/promotion-profile.example.json").read_text(encoding="utf-8")
    )
    profile["deciding_split"] = "validation_protected"
    path = tmp_path / "promocao.json"
    path.write_text(json.dumps(profile), encoding="utf-8")
    sentinels = CORPUS / "examples/sentinel-set.example.json"
    gate = ["--result", str(result), "--profile", str(path), "--sentinels", str(sentinels)]
    code, decision = run(str(manifest), *gate, command="corpus-gate")
    assert code == 3 and decision["decision"] == "REJECT"
    # only the negative of that split ran: the gate refuses an incomplete result
    assert any("par sem resultado" in p for p in decision["problems"])


def test_a_result_needs_verdicts_and_a_known_split(tmp_path: Path, ran) -> None:
    manifest, root, candidates = ran
    result = str(tmp_path / "r.json")
    code, _ = evaluate(manifest, root, candidates, "--result", result, "--split", "development")
    assert code == 1
    verify(manifest, root, candidates, tmp_path / "v")
    extra = ["--verdicts", str(tmp_path / "v"), "--result", result, "--split", "outra"]
    code, report = evaluate(manifest, root, candidates, *extra)
    assert code == 3 and "benchmark-result não gravado" in report["problems"][0]
    assert not Path(result).exists()
