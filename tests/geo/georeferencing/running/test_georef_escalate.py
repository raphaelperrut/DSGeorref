"""EPIC-050 Lote 3: `ops georef-escalate` over the synthetic corpus (ADR-051, decision D3).

The AI matcher here is a stand-in (RootSIFT dressed as the external matcher, as in the
Lote 2 test of the port), so no model nor ONNX Runtime is needed: what is checked is the
escalation itself. The real pack is checked by `ops modelpack-probe`."""

import dataclasses
import json
import shutil
from pathlib import Path

import jsonschema
import pytest
from conftest import NEGATIVE, POSITIVE, ROOT, build_corpus, matching_profile, run
from dsgeorref_ai.contexts.ai_recovery.adapters.escalation import commands as escalation
from dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.loading import LoadedMatcher
from dsgeorref_ai.contexts.ai_recovery.domain import RunnerSettings
from dsgeorref_ai.contexts.ai_recovery.domain.escalation import (
    ELIGIBLE,
    ESCALATION_SCHEMA_VERSION,
    NOT_ELIGIBLE,
    Classic,
    judge,
)
from dsgeorref_geo.contexts.georeferencing.adapters.vision.features import detect
from dsgeorref_geo.contexts.georeferencing.adapters.vision.matching import match
from dsgeorref_geo.contexts.georeferencing.domain.homography import MatcherUse, parse_profile

SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
SCHEMA = json.loads(
    (
        ROOT / "contracts/contexts/ai_recovery/ai/registro-de-casadores/escalation.schema.json"
    ).read_text(encoding="utf-8")
)
PACK = ROOT / "infra/ai/model-packs/disk-lightglue-onnx-1.0.0.json"
LOFTR = ROOT / "infra/ai/model-packs/loftr-outdoor-onnx-1.0.0.json"
REGISTRY = ROOT / "infra/ai/matcher-registry.json"
USE = MatcherUse(
    matcher_id="disk-lightglue",
    matcher_version="1.0.0",
    capability="ia-lightglue@1.0.0",
    pack_id="disk-lightglue-onnx",
    pack_version="1.0.0",
    pack_sha256="c" * 64,
    runtime="onnxruntime",
    runtime_version="1.32.0",
    determinism_level="BOUNDED_NONDETERMINISTIC",
)


class StandIn:
    def __init__(self, profile):
        self.profile, self.settings = profile, RunnerSettings()

    def match(self, target, target_mask, reference, reference_mask):
        det = self.profile.detection
        args = (det.tile_px, det.tile_overlap_px, det.max_features_per_tile)
        a, b = detect(target, target_mask, *args), detect(reference, reference_mask, *args)
        found = match(a, b, target.shape, self.profile.matching, 7)
        return a.xy[found.target], b.xy[found.reference], len(a), len(b)


@pytest.fixture(scope="module")
def classic(tmp_path_factory: pytest.TempPathFactory, pair):
    """The classic run, verified twice: with the example SGV (both accepted) and with a
    stricter one (both rejected)."""
    base = tmp_path_factory.mktemp("classica")
    manifest, root = build_corpus(base, pair)
    profile = matching_profile(base)
    out = base / "candidatos"
    args = [str(manifest), "--profile", str(profile), "--out", str(out), "--root", str(root)]
    assert run(*args, "--pair", POSITIVE, "--pair", NEGATIVE)[0] == 0
    strict = json.loads((SGV / "examples/sgv-profile.example.json").read_text(encoding="utf-8"))
    strict["hard_limits"]["min_inliers"] = 100000
    (base / "sgv-estrito.json").write_text(json.dumps(strict), encoding="utf-8")
    for name, sgv in (
        ("aceitos", SGV / "examples/sgv-profile.example.json"),
        ("rejeitados", base / "sgv-estrito.json"),
    ):
        verify = [str(manifest), "--candidates", str(out), "--sgv-profile", str(sgv)]
        assert (
            run(*verify, "--out", str(base / name), "--root", str(root), command="georef-verify")[0]
            == 0
        )
    return base, manifest, root, profile, out


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch, classic):
    profile = parse_profile(json.loads(classic[3].read_text(encoding="utf-8")))
    loaded = LoadedMatcher(StandIn(profile), USE, {}, "Apache-2.0")  # type: ignore[arg-type]
    monkeypatch.setattr(escalation, "load_matcher", lambda *_args: loaded)


def escalate(classic, verdicts: str, out: Path, *extra: str, pack_dir: Path | None = None):
    base, manifest, root, profile, candidates = classic
    args = [str(manifest), "--classic", str(candidates), "--verdicts", str(base / verdicts)]
    args += ["--profile", str(profile), "--out", str(out), "--root", str(root)]
    args += [
        "--modelpack",
        str(PACK),
        "--pack-dir",
        str(pack_dir or base),
        "--registry",
        str(REGISTRY),
    ]
    return run(*args, *extra, command="georef-escalate")


def test_accepted_pairs_never_escalate(tmp_path: Path, classic, stand_in) -> None:
    code, report = escalate(classic, "aceitos", tmp_path / "ia")
    jsonschema.validate(report, SCHEMA)
    assert code == 0 and report["ok"] and report["escalated"] == 0 and report["eligible"] == 0
    assert {r["reason"] for r in report["pairs"]} == {"classic_accepted"}
    assert all(r["decision"] == "not_eligible" and r["ai"] is None for r in report["pairs"])
    assert not (tmp_path / "ia" / "run.json").exists()  # nothing ran with the AI


def test_rejected_pairs_escalate_and_go_through_the_same_sgv(
    tmp_path: Path, classic, stand_in
) -> None:
    code, report = escalate(classic, "rejeitados", tmp_path / "ia")
    jsonschema.validate(report, SCHEMA)
    assert code == 0 and report["ok"] and report["escalated"] == 2
    assert {r["reason"] for r in report["pairs"]} == {"sgv_rejected"}
    assert all("insufficient_evidence" in r["detail"] for r in report["pairs"])
    assert report["ai_estimated"] == 2 and report["matcher"]["matcher_id"] == "disk-lightglue"
    out = tmp_path / "ia"
    ran = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert ran["runner"]["kind"] == "model" and ran["runner"]["model"]["license"] == "Apache-2.0"
    assert ran["runner"]["libraries"]["onnxruntime"] == "1.32.0"
    candidate = json.loads((out / f"{POSITIVE}.json").read_text(encoding="utf-8"))
    assert (
        candidate["schema_version"] == "1.4.0"
        and candidate["matcher"]["pack_id"] == "disk-lightglue-onnx"
    )
    assert json.loads((out / "escalation.json").read_text(encoding="utf-8")) == report
    # the same georef-verify judges the AI candidates like any other
    manifest, root = classic[1], classic[2]
    verify = [
        str(manifest),
        "--candidates",
        str(out),
        "--sgv-profile",
        str(SGV / "examples/sgv-profile.example.json"),
    ]
    code, verdicts = run(
        *verify, "--out", str(tmp_path / "v"), "--root", str(root), command="georef-verify"
    )
    assert code == 0 and verdicts["accepted"] == 2


def test_the_budget_leaves_pairs_over_it_explicitly(tmp_path: Path, classic, stand_in) -> None:
    code, report = escalate(classic, "rejeitados", tmp_path / "ia", "--max-pairs", "1")
    assert code == 3 and not report["ok"]
    assert [r["decision"] for r in report["pairs"]] == ["escalated", "over_budget"]
    assert report["over_budget"] == 1 and report["pairs"][1]["ai"] is None


def test_without_a_usable_pack_the_eligible_are_unavailable(tmp_path: Path, classic) -> None:
    code, report = escalate(classic, "rejeitados", tmp_path / "ia", pack_dir=tmp_path)
    jsonschema.validate(report, SCHEMA)
    assert code == 3 and not report["available"] and report["unavailable"] == 2
    assert "files" in report["unavailable_reason"] and report["matcher"] is None
    assert not (tmp_path / "ia" / "run.json").exists()


def test_unusable_inputs_exit_1(tmp_path: Path, classic, stand_in) -> None:
    base = classic[0]
    masks = tmp_path / "mascaras"
    masks.mkdir()
    (masks / "masks.json").write_text("{}", encoding="utf-8")
    assert escalate(classic, "rejeitados", tmp_path / "a", "--masks", str(masks))[0] == 1
    assert escalate(classic, "rejeitados", tmp_path / "b", "--max-pairs", "0")[0] == 1
    assert escalate(classic, "rejeitados", base / "candidatos")[0] == 1  # same folder
    done = tmp_path / "c"
    assert escalate(classic, "rejeitados", done)[0] == 0
    assert escalate(classic, "rejeitados", done)[0] == 1  # never over an earlier escalation
    # an AI run is not a classic checkpoint
    fake = tmp_path / "falsa"
    shutil.copytree(done, fake)
    args = [str(classic[1]), "--classic", str(fake), "--verdicts", str(base / "rejeitados")]
    args += ["--profile", str(classic[3]), "--out", str(tmp_path / "d"), "--root", str(classic[2])]
    args += ["--modelpack", str(PACK), "--pack-dir", str(base), "--registry", str(REGISTRY)]
    assert run(*args, command="georef-escalate")[0] == 1


def test_a_pair_the_ai_fails_on_never_stops_the_batch(
    tmp_path: Path, classic, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Out of memory on one pair (as the first AST-10 run met) is that pair's problem."""
    from dsgeorref_geo.contexts.georeferencing.domain.homography import ExternalMatcherFailed

    profile = parse_profile(json.loads(classic[3].read_text(encoding="utf-8")))

    class FailsFirst(StandIn):
        calls = 0

        def match(self, *images):
            FailsFirst.calls += 1
            if FailsFirst.calls == 1:
                raise ExternalMatcherFailed("o casador de IA falhou neste par: bad allocation")
            return super().match(*images)

    loaded = LoadedMatcher(FailsFirst(profile), USE, {}, "Apache-2.0")  # type: ignore[arg-type]
    monkeypatch.setattr(escalation, "load_matcher", lambda *_args: loaded)
    code, report = escalate(classic, "rejeitados", tmp_path / "ia")
    assert code == 3 and report["ai_problems"] == 1 and report["ai_estimated"] == 1
    first, second = report["pairs"]
    assert "bad allocation" in first["ai"]["problem"] and second["ai"]["status"] == "estimated"


# The canonical evidence of the EPIC-050 requirements (REQUIREMENT_INDEX).


def _pair(**change: object) -> Classic:
    base = {"pair_id": "p", "kind": "positive", "status": "estimated", "failure": None}
    base |= {"verdict": "accepted", "failure_class": None}
    return Classic(**{**base, **change})  # type: ignore[arg-type]


def test_ai_escalation_decision_01() -> None:
    """REQ-AIE-001: every classic outcome falls in a typed, closed taxonomy, and the
    eligibility it gives is versioned in the report schema."""
    cases = {
        "classic_failed": _pair(status="failed", failure="too_few_matches", verdict=None),
        "sgv_rejected": _pair(verdict="rejected", failure_class="implausible_geometry"),
        "classic_accepted": _pair(),
        "classic_reviewable": _pair(verdict="reviewable"),
        "classic_problem": _pair(status=None, verdict=None, problem="imagem ilegível"),
        "verdict_missing": _pair(verdict=None),
    }
    for reason, pair in cases.items():
        decision = judge(pair)
        assert decision.reason == reason and decision.eligible == (reason in ELIGIBLE)
    semi_dense = {"sparse_reviewable"}  # only on the semi-dense rung (EPIC-112)
    assert set(cases) | semi_dense == set(ELIGIBLE) | set(NOT_ELIGIBLE)
    assert SCHEMA["properties"]["schema_version"]["const"] == ESCALATION_SCHEMA_VERSION


def test_ai_escalation_decision_02(tmp_path: Path, classic, stand_in) -> None:
    """REQ-AIE-002: AI starts only after the classic checkpoint (its run and SGV verdicts),
    by an explicit trigger: no verdict or a classic problem never escalates, an AI run is
    not a checkpoint, and nothing runs unless `georef-escalate` is called with a pack."""
    assert not judge(_pair(verdict=None)).eligible
    assert not judge(_pair(status=None, verdict=None, problem="x")).eligible
    base = classic[0]
    done = tmp_path / "ia"
    assert escalate(classic, "rejeitados", done)[0] == 0
    args = [str(classic[1]), "--classic", str(done), "--verdicts", str(base / "rejeitados")]
    args += ["--profile", str(classic[3]), "--out", str(tmp_path / "x"), "--root", str(classic[2])]
    args += ["--modelpack", str(PACK), "--pack-dir", str(base), "--registry", str(REGISTRY)]
    assert run(*args, command="georef-escalate")[0] == 1


def test_ai_escalation_decision_06(tmp_path: Path, classic) -> None:
    """REQ-AIE-006: AI is optional; without a usable pack the eligible pairs are
    `unavailable` with the reason, and the classic run stays as it was."""
    before = sorted(p.name for p in classic[4].iterdir())
    code, report = escalate(classic, "rejeitados", tmp_path / "ia", pack_dir=tmp_path)
    assert code == 3 and not report["available"] and report["unavailable_reason"]
    assert all(r["decision"] == "unavailable" and r["ai"] is None for r in report["pairs"])
    assert sorted(p.name for p in classic[4].iterdir()) == before


def test_ai_escalation_decision_07(tmp_path: Path, classic, stand_in) -> None:
    """REQ-AIE-007: AI candidates are judged by the same, independent SGV (the escalation
    writes no verdict), and a `reviewable` classic verdict goes to a person, not to AI."""
    assert not judge(_pair(verdict="reviewable")).eligible
    out = tmp_path / "ia"
    assert escalate(classic, "rejeitados", out)[0] == 0
    assert not any("verdict" in p.name for p in out.iterdir())
    manifest, root = classic[1], classic[2]
    sgv = str(SGV / "examples/sgv-profile.example.json")
    verify = [str(manifest), "--candidates", str(out), "--sgv-profile", sgv]
    code, verdicts = run(
        *verify, "--out", str(tmp_path / "v"), "--root", str(root), command="georef-verify"
    )
    assert code == 0 and verdicts["accepted"] == 2


def test_ai_escalation_decision_09(tmp_path: Path, classic, stand_in) -> None:
    """REQ-AIE-009: the report explains, per pair, the eligibility (reason and words), the
    model (matcher and pinned pack), the cost (seconds, budget) and the result, and it
    never carries a verdict: quality gates stay with the SGV."""
    code, report = escalate(classic, "rejeitados", tmp_path / "ia", "--max-pairs", "1")
    assert code == 3
    assert report["matcher"]["pack_id"] == "disk-lightglue-onnx" and report["seconds"] >= 0
    assert report["over_budget"] == 1
    for row in report["pairs"]:
        assert row["reason"] in ELIGIBLE and row["detail"]
        assert "verdict" not in (row["ai"] or {})
    assert report["pairs"][0]["ai"]["status"] == "estimated"


def test_hybrid_matcher_escalation_provenance_no_ai_installation(
    tmp_path: Path, classic, stand_in
) -> None:
    """REQ-MCH-001: the classic candidates carry no matcher (null) and need no AI at all;
    an AI candidate says which matcher, capability, pinned pack and runtime made it."""
    for path in classic[4].glob("ast*.json"):
        assert json.loads(path.read_text(encoding="utf-8"))["matcher"] is None
    out = tmp_path / "ia"
    assert escalate(classic, "rejeitados", out)[0] == 0
    candidate = json.loads((out / f"{POSITIVE}.json").read_text(encoding="utf-8"))
    assert candidate["schema_version"] == "1.4.0"
    record = candidate["matcher"]
    assert record["capability"] == "ia-lightglue@1.0.0" and record["runtime"] == "onnxruntime"
    assert record["pack_sha256"] == USE.pack_sha256


def test_the_estimation_sweep_runs_over_the_ai_matcher(
    tmp_path: Path, classic, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EPIC-051 Lote 3: with --modelpack, BC-009 builds the AI run and the geo sweep
    estimates over its correspondences; every variant's candidates name the matcher."""
    from dsgeorref_ai.contexts.ai_recovery.adapters.escalation import sweeping

    profile = parse_profile(json.loads(classic[3].read_text(encoding="utf-8")))
    loaded = LoadedMatcher(StandIn(profile), USE, {}, "Apache-2.0")  # type: ignore[arg-type]
    monkeypatch.setattr(sweeping, "try_matcher", lambda *_args: (loaded, None))
    base, manifest, root, matching, _ = classic
    out = tmp_path / "varredura"
    args = [str(manifest), "--profile", str(matching), "--out", str(out), "--root", str(root)]
    args += ["--grid", "USAC_MAGSAC:5", "--grid", "RANSAC:8", "--modelpack", str(PACK)]
    args += ["--pack-dir", str(base), "--registry", str(REGISTRY)]
    code, report = run(*args, command="georef-estimation-sweep")
    assert code == 0 and report["matcher"]["pack_id"] == "disk-lightglue-onnx"
    for row in report["variants"]:
        candidate = json.loads((out / row["folder"] / f"{POSITIVE}.json").read_text("utf-8"))
        assert candidate["matcher"]["pack_sha256"] == USE.pack_sha256
        assert candidate["estimation"]["method"] == row["method"]
    # a pack that cannot run here makes the sweep unusable
    monkeypatch.setattr(sweeping, "try_matcher", lambda *_args: (None, "sem ONNX Runtime"))
    args[args.index(str(out))] = str(tmp_path / "outra")
    code, report = run(*args, command="georef-estimation-sweep")
    assert code == 1 and "sem ONNX Runtime" in report["problems"][0]


def _judged(classic, candidates: Path, sgv: Path, out: Path) -> Path:
    verify = [str(classic[1]), "--candidates", str(candidates), "--sgv-profile", str(sgv)]
    code, _ = run(*verify, "--out", str(out), "--root", str(classic[2]), command="georef-verify")
    assert code == 0
    return out


def test_semi_dense_matcher_after_the_sparse_one_only_candidates(
    tmp_path: Path, classic, stand_in, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-AI-018: the semi-dense pack (LoFTR) starts from the sparse matcher's run, never
    from the classic one; it runs only the pairs the SGV rejected there, from its pinned
    pack, and writes candidates, never a verdict: the same georef-verify judges them. (The
    photo over the model's limit is refused in test_loftr_runner.py.)"""
    sparse = tmp_path / "esparso"
    assert escalate(classic, "rejeitados", sparse)[0] == 0
    strict = classic[0] / "sgv-estrito.json"
    example = SGV / "examples/sgv-profile.example.json"
    rejected = _judged(classic, sparse, strict, tmp_path / "rejeitados")
    accepted = _judged(classic, sparse, example, tmp_path / "aceitos")
    use = dataclasses.replace(USE, matcher_id="loftr", capability="ia-loftr@1.0.0",
                              pack_id="loftr-outdoor-onnx")  # fmt: skip
    profile = parse_profile(json.loads(classic[3].read_text(encoding="utf-8")))
    loaded = LoadedMatcher(StandIn(profile), use, {}, "Apache-2.0")  # type: ignore[arg-type]
    monkeypatch.setattr(escalation, "load_matcher", lambda *_args: loaded)

    def semi_dense(checkpoint: Path, verdicts: Path, out: Path):
        args = [str(classic[1]), "--classic", str(checkpoint), "--verdicts", str(verdicts)]
        args += ["--profile", str(classic[3]), "--out", str(out), "--root", str(classic[2])]
        args += ["--modelpack", str(LOFTR), "--pack-dir", str(tmp_path)]
        return run(*args, "--registry", str(REGISTRY), command="georef-escalate")

    out = tmp_path / "semi-denso"
    code, report = semi_dense(sparse, rejected, out)
    jsonschema.validate(report, SCHEMA)
    assert code == 0 and report["checkpoint"] == "disk-lightglue" and report["escalated"] == 2
    assert report["matcher"]["pack_id"] == "loftr-outdoor-onnx"
    candidate = json.loads((out / f"{POSITIVE}.json").read_text(encoding="utf-8"))
    assert candidate["matcher"]["matcher_id"] == "loftr"
    assert not any("verdict" in p.name for p in out.iterdir())
    _judged(classic, out, example, tmp_path / "vereditos")
    # a pair the sparse matcher solved is never matched again
    code, report = semi_dense(sparse, accepted, tmp_path / "nada")
    assert code == 0 and report["escalated"] == 0
    # the classic run is not its checkpoint, nor is its own run
    for wrong in (classic[4], out):
        code, answer = semi_dense(wrong, classic[0] / "rejeitados", tmp_path / wrong.name)
        assert code == 1 and "disk-lightglue" in answer["problems"][0], answer


def test_a_reviewable_pair_of_the_sparse_matcher_gets_the_semi_dense_one() -> None:
    """EPIC-112 Lote 3: on the semi-dense rung a reviewable pair is tried again (the cascade
    keeps the best verdict); an accepted one never is, and the classic rung is as it was."""
    reviewable = judge(_pair(verdict="reviewable"), "disk-lightglue")
    assert reviewable.eligible and reviewable.reason == "sparse_reviewable"
    assert not judge(_pair(verdict="accepted"), "disk-lightglue").eligible
    assert not judge(_pair(verdict="reviewable")).eligible
