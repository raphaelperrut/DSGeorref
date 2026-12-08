"""EPIC-029 Lote 2: the eligibility planner (REQ-AI-014, ADR-051) decides, before anything
runs, which capabilities are eligible for a plan, and records why the others are not."""

import copy
import io
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref.contexts.processing_plan.adapters.catalog.loading import load_catalogs
from dsgeorref.contexts.processing_plan.domain import catalog, planner

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OFFICIAL = ROOT / "infra/processing-plan"
CONTRACT = ROOT / "contracts/contexts/processing_plan/geo/etapas-e-capabilities"
Doc = dict[str, Any]
STAGES, CAPABILITIES = load_catalogs(OFFICIAL)
CAPABILITY_DOC = json.loads((OFFICIAL / "capability-catalog.json").read_text(encoding="utf-8"))


def _json(name: str) -> Doc:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


CONTEXT = _json("examples/planning-context.example.json")


def _plan(context: Doc, capabilities: catalog.CapabilityCatalog = CAPABILITIES) -> Doc:
    return planner.eligibility(STAGES, capabilities, planner.parse_context(context, STAGES))


def _decision(report: Doc, capability_id: str) -> Doc:
    return next(d for d in report["decisions"] if d["capability"].startswith(f"{capability_id}@"))


def _codes(report: Doc, capability_id: str) -> list[str]:
    return [r["code"] for r in _decision(report, capability_id)["reasons"]]


def _with(**changes: Any) -> Doc:
    context = copy.deepcopy(CONTEXT)
    context.update(changes)
    return context


def _catalog(change: Any) -> catalog.CapabilityCatalog:
    document = copy.deepcopy(CAPABILITY_DOC)
    change(document["capabilities"])
    return catalog.parse_capability_catalog(document, STAGES)


def test_stage_precondition_budget_evidence_planner() -> None:
    """REQ-AI-014 canonical test: stage, preconditions, budget, available evidence and the
    pinned profiles decide eligibility, deterministically, with every reason recorded."""
    report = _plan(CONTEXT)
    for schema, document in (
        ("planning-context.schema.json", CONTEXT),
        ("eligibility-report.schema.json", report),
    ):
        jsonschema.Draft202012Validator.check_schema(_json(schema))
        jsonschema.validate(document, _json(schema))
    assert report == _json("examples/eligibility-report.example.json")
    assert report["blocked_stages"] == []
    # Evidence: no approximate location, so the bootstrap waits; the sheet prior serves.
    assert _codes(report, "janela-do-manifesto") == ["missing_precondition"]
    assert _decision(report, "busca-provavel")["eligible"]
    # Deterministic: same catalogs and context, in any written order, same report.
    shuffled = _with(evidence=CONTEXT["evidence"][::-1])
    shuffled["profiles"] = dict(reversed(list(CONTEXT["profiles"].items())))
    assert _plan(shuffled) == report
    # Stage: a plan without provenance refuses that capability for that reason only.
    assert _codes(_plan(_with(stages=CONTEXT["stages"][:3])), "proveniencia") == [
        "stage_not_in_plan"
    ]
    # Budget: the classical matcher costs 4 work units per image.
    poor = _plan(_with(budget={"work_units_per_item": 3, "network": False}))
    assert _codes(poor, "classico") == ["budget_exceeded"]
    assert _decision(poor, "classico")["reasons"][0]["detail"] == "4 > 3"
    # Profile: without a pinned matching profile, matching is blocked, and so is what needs
    # its homography: an earlier stage counts only when it has an eligible capability.
    unpinned = copy.deepcopy(CONTEXT)
    del unpinned["profiles"]["matching_profile"]
    blocked = _plan(unpinned)
    assert _codes(blocked, "classico") == ["profile_not_pinned"]
    assert _codes(blocked, "sgv") == ["missing_precondition"]
    assert blocked["blocked_stages"] == ["matching", "verification", "output", "provenance"]
    # Every reason that applies is recorded, in a fixed order.
    worst = _with(stages=["matching"], evidence=[], profiles={})
    worst["budget"] = {"work_units_per_item": 1, "network": False}
    assert _codes(_plan(worst), "busca-provavel") == [
        "stage_not_in_plan",
        "missing_precondition",
        "profile_not_pinned",
        "budget_exceeded",
    ]


def _neural(capabilities: list[Doc]) -> None:
    matcher = copy.deepcopy(next(c for c in capabilities if c["capability_id"] == "classico"))
    matcher.update(capability_id="matcher-neural", kind="ai", profile_kind=None)
    matcher["inputs"] = [*matcher["inputs"], "classic_failure"]
    matcher["preconditions"] = ["reference_candidates", "classic_failure"]
    capabilities.append(matcher)


def test_ai_waits_for_a_typed_classic_failure() -> None:
    capabilities = _catalog(_neural)
    first = _plan(CONTEXT, capabilities)
    assert _codes(first, "matcher-neural") == ["classic_baseline_required"]
    assert _decision(first, "classico")["eligible"]
    after = _plan(_with(evidence=[*CONTEXT["evidence"], "classic_failure"]), capabilities)
    assert _decision(after, "matcher-neural")["eligible"]


def test_a_capability_that_uses_the_network_needs_a_plan_that_allows_it() -> None:
    def online(capabilities: list[Doc]) -> None:
        capabilities[1]["budget"]["network"] = True  # busca-provavel

    capabilities = _catalog(online)
    assert _codes(_plan(CONTEXT, capabilities), "busca-provavel") == ["network_not_allowed"]
    allowed = _with(budget={"work_units_per_item": 8, "network": True})
    assert _decision(_plan(allowed, capabilities), "busca-provavel")["eligible"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda c: c.update(stages=["matching", "reference_search"]), "ordem do catálogo"),
        (lambda c: c.update(stages=[]), "ao menos uma etapa"),
        (lambda c: c.update(stages=["saida"]), "stages usa só"),
        (lambda c: c.update(evidence=["foto"]), "evidence usa só"),
        (lambda c: c["profiles"].update(sgv_profile="abc"), "SHA-256"),
        (lambda c: c["profiles"].update(quality_profile="0" * 64), "profiles usa só"),
        (lambda c: c["budget"].update(work_units_per_item=0), "inteiro >= 1"),
        (lambda c: c.update(extra=True), "chaves devem ser exatamente"),
    ],
)
def test_a_malformed_context_fails_closed(change: Any, message: str) -> None:
    context = copy.deepcopy(CONTEXT)
    change(context)
    with pytest.raises(catalog.PlanError, match=message):
        planner.parse_context(context, STAGES)


def _cli(*argv: str) -> tuple[int, Doc]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(["ops", "plan-eligibility", *argv], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err)
    return code, json.loads(out.getvalue())


def test_ops_plan_eligibility(tmp_path: Path) -> None:
    example = str(CONTRACT / "examples/planning-context.example.json")
    code, report = _cli(example, "--catalog", str(OFFICIAL))
    assert code == 0 and report == _json("examples/eligibility-report.example.json")
    poor = tmp_path / "contexto.json"
    poor.write_text(json.dumps(_with(budget={"work_units_per_item": 3, "network": False})))
    code, report = _cli(str(poor), "--catalog", str(OFFICIAL))
    assert code == 3 and report["blocked_stages"] == [
        "matching",
        "verification",
        "output",
        "provenance",
    ]
    poor.write_text("[", encoding="utf-8")
    code, report = _cli(str(poor), "--catalog", str(OFFICIAL))
    assert code == 1 and report["ok"] is False
    code, report = _cli(example, "--catalog", str(tmp_path))
    assert code == 1 and "catálogo ilegível" in report["problems"][0]
