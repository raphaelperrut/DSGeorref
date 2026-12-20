"""EPIC-065 Lote 3 (ADR-071 D8, REQ-BEX-005): the PlanVariant on the AST-10.

The four photos the CBERS cascade left without a result (03709, 11790, 11791, 11797: refused
by the SGV with `insufficient_evidence` against their neighbours, benchmarks of EPIC-053 and
EPIC-057) are the parent plan's images, by the corpus SHA-256. `lot-retry` suggests a variant
for the SGV's code (`verification.insufficient_evidence`, new_attempt). The accepted variants
follow what the EPIC-059 run did: another reference source (the spatiotemporal scene search,
with its profile, the recipes and the network), then the AI matcher with its profile and the
budget it costs, then another AI profile; a fourth is past the budget. The negatives are
refused: the same plan again, another SGV, a technical or a hopeless reason, an image the
parent does not have. Profiles are pinned by the canonical digest of the repo files. The
benchmark is exactly what this module derives."""

import copy
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from dsgeorref.contexts.processing_plan.adapters.catalog.loading import load_catalogs
from dsgeorref.contexts.processing_plan.domain import catalog, plan
from dsgeorref.contexts.processing_plan.domain.catalog.fields import digest
from dsgeorref.contexts.processing_plan.domain.plan.variants import Reason, derive
from dsgeorref.contexts.result_reporting.adapters.lot.retry import variants
from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import official_taxonomy

ROOT = Path(__file__).resolve().parents[4]
CORPUS = ROOT / "infra/benchmarks/corpora/ast10-mi1991"
BENCHMARK = CORPUS / "benchmark-epic-065-variantes.json"
CATALOGS = load_catalogs(ROOT / "infra/processing-plan")
PLANS = ROOT / "contracts/contexts/processing_plan/geo/etapas-e-capabilities/examples"
MATCHING = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/examples"
PHOTOS = ("ast10-03709", "ast10-11790", "ast10-11791", "ast10-11797")
NAMESPACE = uuid.UUID("6f1d8a52-6c35-4f0e-9a51-0d6a0c0b0e65")  # asset ids of the benchmark
PIN_FILES = {
    "matching_ia_030": MATCHING / "matching-profile-ia-0.3.0.example.json",
    "matching_ia_020": MATCHING / "matching-profile-ia-0.2.0.example.json",
    "scene_search_profile": ROOT / "infra/discovery-profiles/busca-espacotemporal-0.4.0.json",
    "reference_recipes": ROOT / "infra/discovery-profiles/receitas-de-referencia-0.3.0.json",
    "sgv_030": ROOT / "infra/quality-profiles/official/profiles/sgv-aerofoto-historica@0.3.0.json",
    "sgv_010": ROOT / "infra/quality-profiles/official/profiles/sgv-aerofoto-historica@0.1.0.json",
}


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _pins() -> dict[str, str]:
    return {name: digest(_json(path)) for name, path in PIN_FILES.items()}


def _id(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


def _parent(pins: dict[str, str]) -> plan.ProcessingPlan:
    """The plan of the CBERS cascade for the four photos (the contract's example plan, with
    the corpus photos and the official SGV)."""
    assets = {a["asset_id"]: a for a in _json(CORPUS / "corpus-manifest.json")["assets"]}
    document = copy.deepcopy(_json(PLANS / "processing-plan.example.json"))
    document["id"] = _id("plano-cbers")
    document["inputs"] = sorted(
        ({"asset_id": _id(p), "sha256": assets[p]["sha256"]} for p in PHOTOS),
        key=lambda i: i["asset_id"],
    )
    document["profiles"]["sgv_profile"] = pins["sgv_030"]
    document["quality_profile_id"] = "sgv-aerofoto-historica@0.3.0"
    document["digest"] = plan.content_digest(document)
    return plan.parse_plan(document)


def _edges(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        mine = [node] if {"dependent", "reason"} <= set(node) else []
        return mine + [e for v in node.values() for e in _edges(v)]
    return [e for v in node for e in _edges(v)] if isinstance(node, list) else []


def _rows() -> list[dict[str, Any]]:
    """The photos as lot-retry sees them: the SGV refused 03709, 11790 and 11797 against
    their neighbours with its own code (benchmark of EPIC-053); 11791 had no candidate at
    all (EPIC-057), a reason with no failure code."""
    refused = {
        e["dependent"].removesuffix("-positivo")
        for e in _edges(_json(CORPUS / "benchmark-epic-053-grafo.json"))
        if e["reason"] == "sgv_rejected:insufficient_evidence"
    }
    return [
        {"image_id": p, "reason": "sgv_rejected:insufficient_evidence"}
        if p in refused
        else {"image_id": p, "reason": "no_candidate"}
        for p in PHOTOS
    ]


def _variant(parent: plan.ProcessingPlan, edits: dict[str, Any], reason: Reason, n: int) -> Any:
    return derive(parent, edits, reason, _id(f"variante-{n}"), CATALOGS)


def _refusals(parent: plan.ProcessingPlan, reason: Reason, pins: dict[str, str]) -> list[Any]:
    taxonomy = official_taxonomy()

    def code(name: str) -> Reason:
        entry = taxonomy.entry(name)
        return Reason(name, entry.retryability if entry else None, taxonomy.version)

    other = {"profiles": {"matching_profile": pins["matching_ia_020"]}}
    cases = [
        ("mesmo plano, só as fotos", {"inputs": [_id(PHOTOS[0])]}, reason),
        (
            "outro SGV",
            {**other, "profiles": {**other["profiles"], "sgv_profile": pins["sgv_010"]}},
            reason,
        ),
        ("motivo técnico", other, code("acquisition.timeout")),
        ("motivo sem saída", other, code("acquisition.paid_blocked")),
        ("motivo fora da taxonomia", other, code("insufficient_evidence")),
        ("foto fora do plano", {**other, "inputs": [_id("ast10-03702")]}, reason),
    ]
    out = []
    for name, edits, why in cases:
        with pytest.raises(catalog.PlanError) as refused:
            _variant(parent, edits, why, 99)
        out.append({"case": name, "reason": why.code, "refused": str(refused.value)})
    return out


def build() -> dict[str, Any]:
    pins = _pins()
    parent = _parent(pins)
    suggested = variants(_rows(), official_taxonomy())
    taxonomy = official_taxonomy()
    code = suggested[0]["reason"]
    reason = Reason(code, taxonomy.entry(code).retryability, taxonomy.version)  # type: ignore[union-attr]
    capabilities = list(parent.capabilities)
    steps = [
        {  # the reference source of EPIC-059: the scene search, its recipes and the network
            "capabilities": ["busca-espacotemporal@1.0.0", *capabilities[1:]],
            "profiles": {
                "scene_search_profile": pins["scene_search_profile"],
                "reference_recipes": pins["reference_recipes"],
            },
            "budgets": {"network": True},
        },
        {  # the AI matcher (EPIC-050) with its profile and the budget it costs
            "capabilities": ["busca-espacotemporal@1.0.0", "ia-lightglue@1.0.0", *capabilities[2:]],
            "profiles": {"matching_profile": pins["matching_ia_030"]},
            "budgets": {"work_units_per_item": 40},
        },
        {"profiles": {"matching_profile": pins["matching_ia_020"]}},  # another AI profile
    ]
    chain, current = [], parent
    for n, edits in enumerate(steps, 1):
        child, document = _variant(current, edits, reason, n)
        chain.append({"plan": child, "plan_variant": document})
        current = plan.parse_plan(child)
    with pytest.raises(catalog.PlanError) as spent:
        _variant(current, {"profiles": {"matching_profile": pins["matching_ia_030"]}}, reason, 4)
    return {
        "schema_version": "1.0.0",
        "benchmark": "epic-065-variantes",
        "epic": "EPIC-065",
        "issue": 229,
        "description": __doc__,
        "pins": {
            name: {"path": str(p.relative_to(ROOT)), "digest": pins[name]}
            for name, p in PIN_FILES.items()
        },
        "parent": parent.document,
        "lot_retry": suggested,
        "variants": chain,
        "budget_spent": str(spent.value),
        "refusals": _refusals(parent, reason, pins),
        "outcome": {
            "source": "benchmark-epic-059-busca.json",
            "note": "A rodada final do EPIC-059 (19/12) fez o que as variantes 1 e 2 descrevem "
            "(referência alternativa pela busca espaçotemporal e o casador de IA): as quatro "
            "fotos passaram a ter produto.",
        },
    }


def test_the_ast10_plan_variant_benchmark_follows_from_the_domain() -> None:
    assert build() == _json(BENCHMARK)


def test_the_variants_describe_what_changed_and_the_negatives_are_refused() -> None:
    found = _json(BENCHMARK)
    assert [v["photos"] for v in found["lot_retry"]] == [[p for p in PHOTOS if p != "ast10-11791"]]
    assert found["lot_retry"][0]["reason"] == "verification.insufficient_evidence"
    fields = [[c["field"] for c in v["plan_variant"]["changes"]] for v in found["variants"]]
    assert fields[0] == [
        "budgets.network", "capabilities", "profiles.reference_recipes",
        "profiles.scene_search_profile",
    ]  # fmt: skip
    assert fields[1] == ["budgets.work_units_per_item", "capabilities", "profiles.matching_profile"]
    assert fields[2] == ["profiles.matching_profile"]
    roots = {v["plan_variant"]["root"] for v in found["variants"]}
    assert roots == {found["parent"]["digest"]}
    assert [v["plan_variant"]["budget"]["used"] for v in found["variants"]] == [1, 2, 3]
    assert "orçamento de variantes esgotado" in found["budget_spent"]
    expected = ["mesmo plano", "não muda o SGV", "retry técnico", "nova tentativa não muda",
                "fora da taxonomia", "fora do plano original"]  # fmt: skip
    for case, words in zip(found["refusals"], expected, strict=True):
        assert words in case["refused"], case
    assert (CORPUS / found["outcome"]["source"]).is_file()
