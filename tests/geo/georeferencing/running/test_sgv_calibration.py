"""EPIC-025 Lote 4: `ops sgv-calibrate` over the synthetic corpus and
`ops quality-profile-promote` with its evidence (BP-002, REQ-QUAL-004, D4)."""

import copy
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from conftest import NEGATIVE, POSITIVE, ROOT, build_corpus, matching_profile, run
from dsgeorref_geo.contexts.geometric_quality.adapters.profiles import commands as reg
from dsgeorref_geo.contexts.geometric_quality.domain import sgv
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.benchmark import candidate_identity

SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
EXAMPLE = SGV / "examples/sgv-profile.example.json"
OFFICIAL = ROOT / "infra/quality-profiles/official"
DAY = "2026-12-06"


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory, pair) -> dict[str, Path]:
    """The pipeline and the SGV, once: the development pair, and both pairs."""
    base = tmp_path_factory.mktemp("calibracao")
    manifest, root = build_corpus(base, pair)
    profile = str(matching_profile(base))
    out = {"manifest": manifest, "root": root}
    for name, pairs in (("dev", [POSITIVE]), ("both", [POSITIVE, NEGATIVE])):
        candidates, verdicts = base / f"cand-{name}", base / f"verd-{name}"
        args = [str(manifest), "--profile", profile, "--out", str(candidates), "--root", str(root)]
        assert run(*args, *[x for p in pairs for x in ("--pair", p)])[0] == 0
        verify = [
            str(manifest),
            "--candidates",
            str(candidates),
            "--sgv-profile",
            str(EXAMPLE),
            "--out",
            str(verdicts),
            "--root",
            str(root),
        ]
        assert run(*verify, command="georef-verify")[0] == 0
        out[f"cand-{name}"], out[f"verd-{name}"] = candidates, verdicts
    return out


def calibrate(runs: dict[str, Path], out: Path, name: str = "dev", tolerance: str = "40", extra=()):
    args = [
        str(runs["manifest"]),
        "--candidates",
        str(runs[f"cand-{name}"]),
        "--verdicts",
        str(runs[f"verd-{name}"]),
        "--sgv-profile",
        str(EXAMPLE),
        "--tolerance",
        tolerance,
        "--out",
        str(out),
        "--root",
        str(runs["root"]),
        *extra,
    ]
    return run(*args, command="sgv-calibrate")


def test_the_report_of_the_development_split(tmp_path: Path, runs) -> None:
    code, summary = calibrate(runs, tmp_path / "r.json")
    assert code == 0 and summary["within_budget"] and summary["false_accepts"] == 0
    report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert sgv.check_report(report) == summary["sha256"]
    assert (report["candidates"], report["good"], report["outcome"]["accepted_good"]) == (1, 1, 1)
    assert report["thresholds"] == json.loads(
        json.dumps(
            sgv.thresholds(sgv.parse_sgv_profile(json.loads(EXAMPLE.read_text(encoding="utf-8"))))
        )
    )
    assert len(report["gates"]) == 16 and len(report["sensitivity"]) == 17 * 4
    assert set(report["samples"][0]) == {"run", "pair_id", "kind", "rmse_m", "good", "verdict"}


def test_a_tight_tolerance_turns_the_accept_into_a_false_accept(tmp_path: Path, runs) -> None:
    code, summary = calibrate(runs, tmp_path / "r.json", tolerance="0.01")
    assert code == 0 and summary["false_accepts"] == 1 and not summary["within_budget"]
    code, summary = calibrate(runs, tmp_path / "r2.json", tolerance="0.01", extra=("--budget", "1"))
    assert summary["within_budget"]


def test_only_the_development_split_calibrates(tmp_path: Path, runs) -> None:
    code, summary = calibrate(runs, tmp_path / "r.json", name="both")
    assert code == 3 and "development" in summary["problems"][0]
    assert not (tmp_path / "r.json").exists()


def test_verdicts_of_another_profile_are_refused(tmp_path: Path, runs) -> None:
    strict = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    strict["hard_limits"]["min_inliers"] = 30
    other = tmp_path / "outro.json"
    other.write_text(json.dumps(strict), encoding="utf-8")
    args = [
        str(runs["manifest"]),
        "--candidates",
        str(runs["cand-dev"]),
        "--verdicts",
        str(runs["verd-dev"]),
        "--sgv-profile",
        str(other),
        "--tolerance",
        "40",
        "--out",
        str(tmp_path / "r.json"),
        "--root",
        str(runs["root"]),
    ]
    code, summary = run(*args, command="sgv-calibrate")
    assert code == 3 and "outro perfil" in summary["problems"][0]


# --- promotion -------------------------------------------------------------------------


def calibrated_version(report_sha: str, report: dict[str, Any], **changes: Any) -> dict[str, Any]:
    base = sgv.parse_sgv_profile(json.loads(EXAMPLE.read_text(encoding="utf-8")))
    document = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    document.update(
        profile_version="0.2.0",
        provisional=False,
        calibration={
            "corpus_id": report["corpus_id"],
            "corpus_digest": report["corpus_digest"],
            "split": "development",
            "report_sha256": report_sha,
        },
    )
    document["lineage"].update(
        parent={
            "profile_id": base.profile_id,
            "profile_version": base.profile_version,
            "sha256": base.sha256,
        },
        justification="calibrada no corpus sintético",
    )
    for name, value in changes.items():
        document["review"][name] = value
    return document


def decision(report: dict[str, Any], profile_sha: str, **changes: Any) -> dict[str, Any]:
    identity = candidate_identity(
        report["matching_profile"], {"sha256": profile_sha}, sgv.VERIFIER_VERSION
    )
    document = {
        "decision": "PROMOTE",
        "contaminated": False,
        "corpus_id": report["corpus_id"],
        "corpus_digest": report["corpus_digest"],
        "split": "validation_protected",
        "candidate": identity,
        "profile": {"profile_id": "promocao", "profile_version": "1.0.0"},
        "problems": [],
        "dimensions": [],
        "failed": [],
    }
    return {**document, **changes}


@pytest.fixture
def promotion(tmp_path: Path, runs) -> dict[str, Any]:
    calibrate(runs, tmp_path / "relatorio.json")
    report = json.loads((tmp_path / "relatorio.json").read_text(encoding="utf-8"))
    official = tmp_path / "oficial"
    shutil.copytree(OFFICIAL, official)
    return {
        "tmp": tmp_path,
        "report": report,
        "sha": sgv.check_report(report),
        "official": official,
    }


def _register(p: dict[str, Any], document: dict[str, Any]) -> sgv.SgvProfile:
    path = p["tmp"] / "perfil.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    assert reg.register_file(p["official"], path, "owner", "versão calibrada", DAY)[1] == 0
    return sgv.parse_sgv_profile(document)


def _promote(p: dict[str, Any], ref: str, decided: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = p["tmp"] / "decisao.json"
    path.write_text(json.dumps(decided), encoding="utf-8")
    return run(
        str(p["official"]),
        ref,
        "--report",
        str(p["tmp"] / "relatorio.json"),
        "--decision",
        str(path),
        "--by",
        "owner",
        "--reason",
        "calibrado e aprovado",
        command="quality-profile-promote",
    )


def test_a_calibrated_candidate_is_promoted_with_both_pieces_of_evidence(promotion) -> None:
    p = promotion
    profile = _register(p, calibrated_version(p["sha"], p["report"]))
    decided = decision(p["report"], profile.sha256)
    code, summary = _promote(p, "sgv-aerofoto-historica@0.2.0", decided)
    assert code == 0 and summary["evidence"] == {
        "calibration_report_sha256": p["sha"],
        "gate_decision_sha256": sgv.digest(decided),
    }
    listed, _ = reg.list_file(p["official"])
    states = {r["profile_version"]: r["state"] for r in listed["profiles"]}
    assert states["0.1.0"] == "candidate" and states["0.2.0"] == "official"


@pytest.mark.parametrize(
    "case",
    [
        "provisional",
        "other_thresholds",
        "reject",
        "on_development",
        "other_candidate",
        "other_corpus",
    ],
)
def test_promotion_without_its_evidence_is_refused(promotion, case: str) -> None:
    p = promotion
    if case == "provisional":
        code, summary = _promote(p, "sgv-aerofoto-historica@0.1.0", decision(p["report"], "0" * 64))
    else:
        changes = (
            {"nonaffine_residual_m": {"accept": 20, "reject": 80}}
            if case == "other_thresholds"
            else {}
        )
        profile = _register(p, calibrated_version(p["sha"], p["report"], **changes))
        decided = {
            "reject": decision(
                p["report"], profile.sha256, decision="REJECT", failed=["falso_aceite"]
            ),
            "on_development": decision(p["report"], profile.sha256, split="development"),
            "other_candidate": decision(p["report"], "0" * 64),
            "other_corpus": decision(p["report"], profile.sha256, corpus_digest="1" * 64),
        }.get(case, decision(p["report"], profile.sha256))
        code, summary = _promote(p, "sgv-aerofoto-historica@0.2.0", decided)
    assert code == 3 and summary["problems"]
    assert "official" not in {r["state"] for r in reg.list_file(p["official"])[0]["profiles"]}


def test_a_report_beyond_its_budget_does_not_promote(tmp_path: Path, runs) -> None:
    calibrate(runs, tmp_path / "relatorio.json", tolerance="0.01")
    report = json.loads((tmp_path / "relatorio.json").read_text(encoding="utf-8"))
    p = {
        "tmp": tmp_path,
        "report": report,
        "sha": sgv.check_report(report),
        "official": tmp_path / "oficial",
    }
    shutil.copytree(OFFICIAL, p["official"])
    profile = _register(p, calibrated_version(p["sha"], report))
    code, summary = _promote(p, "sgv-aerofoto-historica@0.2.0", decision(report, profile.sha256))
    assert code == 3 and "orçamento" in summary["problems"][0]


def test_an_edited_report_is_not_the_one_the_profile_names(promotion) -> None:
    p = promotion
    _register(p, calibrated_version(p["sha"], p["report"]))
    edited = copy.deepcopy(p["report"])
    edited["tolerance_m"] = 400.0
    (p["tmp"] / "relatorio.json").write_text(json.dumps(edited), encoding="utf-8")
    profile = sgv.parse_sgv_profile(calibrated_version(p["sha"], p["report"]))
    code, summary = _promote(
        p, "sgv-aerofoto-historica@0.2.0", decision(p["report"], profile.sha256)
    )
    assert code == 3 and "SHA-256" in summary["problems"][0]
