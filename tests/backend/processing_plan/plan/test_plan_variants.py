"""PlanVariant (EPIC-065 Lote 1, ADR-071, REQ-BEX-005): a new versioned algorithmic attempt,
never the same plan again, never another SGV, never for a technical failure."""

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.processing_plan.adapters.catalog.loading import load_catalogs
from dsgeorref.contexts.processing_plan.domain import catalog, plan
from dsgeorref.contexts.processing_plan.domain.plan.variants import (
    Reason,
    derive,
    variant_document,
)

ROOT = Path(__file__).resolve().parents[4]
CATALOGS = load_catalogs(ROOT / "infra/processing-plan")
PLANS = ROOT / "contracts/contexts/processing_plan/geo/etapas-e-capabilities/examples"
VARIANTS = ROOT / "contracts/contexts/processing_plan/geo/variantes-de-plano"
PLAN_SCHEMA = ROOT / "contracts/domain/processing-plan.schema.json"
NEW = Reason("matching.too_few_correspondences", "new_attempt", "1.2.0")
CHILD_ID = "5b0f6f3e-2d1c-4c5e-9a3a-7d2e1f0b6c41"
OTHER_MATCHING = {"profiles": {"matching_profile": "c" * 64}}


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


PARENT = plan.parse_plan(_json(PLANS / "processing-plan.example.json"))
FAILED = PARENT.document["inputs"][1]["asset_id"]


def _derive(edits: dict[str, Any], reason: Reason = NEW, parent: Any = PARENT, **kw: Any) -> Any:
    return derive(parent, edits, reason, CHILD_ID, CATALOGS, **kw)


def test_algorithmic_attempt_is_a_versioned_plan_variant() -> None:
    """REQ-BEX-005 behaviour: the new attempt is a new plan (revision + 1, variant_of with
    the parent and root digests) and a plan-variant document with the reason and each
    change; the contract examples are exactly what the domain derives."""
    child, document = _derive({**OTHER_MATCHING, "inputs": [FAILED]})
    assert child == _json(VARIANTS / "examples/processing-plan-variant.example.json")
    assert document == _json(VARIANTS / "examples/plan-variant.example.json")
    jsonschema.validate(child, _json(PLAN_SCHEMA))
    jsonschema.validate(document, _json(VARIANTS / "plan-variant.schema.json"))
    parsed = plan.parse_plan(child)
    assert parsed.document == child and parsed.digest != PARENT.digest
    assert child["revision"] == 2 and child["schema_version"] == "2.4.0"
    assert child["variant_of"] == {"digest": PARENT.digest, "root": PARENT.digest}
    assert [i["asset_id"] for i in child["inputs"]] == [FAILED]
    assert [c["field"] for c in document["changes"]] == ["inputs", "profiles.matching_profile"]
    assert document["reason"]["code"] == NEW.code
    assert document["budget"] == {"max_variants": 3, "used": 1}
    # read back: the document is recomputed from the two plans
    assert variant_document(PARENT, parsed, NEW, 3) == document


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        (Reason("execution.handler_crashed", "auto_retry", "1.2.0"), "retry técnico"),
        (Reason("input.unavailable", "never", "1.2.0"), "nova tentativa não muda"),
        (Reason("matching.made_up", None, "1.2.0"), "fora da taxonomia"),
    ],
)
def test_a_technical_or_hopeless_reason_is_not_a_variant(reason: Reason, message: str) -> None:
    with pytest.raises(catalog.PlanError, match=message):
        _derive(OTHER_MATCHING, reason)


@pytest.mark.parametrize(
    "edits",
    [
        {},
        {"inputs": [FAILED]},
        {"profiles": {"matching_profile": PARENT.document["profiles"]["matching_profile"]}},
    ],
)
def test_the_same_algorithm_again_is_refused(edits: dict[str, Any]) -> None:
    with pytest.raises(catalog.PlanError, match="mesmo plano"):
        _derive(edits)


def test_the_sgv_is_never_changed() -> None:
    with pytest.raises(catalog.PlanError, match="não muda o SGV"):
        _derive({"profiles": {"sgv_profile": "d" * 64, "matching_profile": "c" * 64}})
    with pytest.raises(catalog.PlanError, match="não muda quality_profile_id"):
        _derive({**OTHER_MATCHING, "quality_profile_id": "sgv-relaxado@0.1.0"})


def test_only_the_parents_images_and_never_the_project() -> None:
    with pytest.raises(catalog.PlanError, match="fora do plano original"):
        _derive({**OTHER_MATCHING, "inputs": ["0193b1a0-0000-7000-8000-0000000000ff"]})
    with pytest.raises(catalog.PlanError, match="ao menos uma imagem"):
        _derive({**OTHER_MATCHING, "inputs": []})
    with pytest.raises(catalog.PlanError, match="não muda project_id"):
        _derive({**OTHER_MATCHING, "project_id": CHILD_ID})


def test_the_catalogs_still_decide() -> None:
    """A variant is planned like any plan: a capability outside the catalog is refused."""
    capabilities = [*PARENT.capabilities]
    capabilities[1] = "inexistente@9.9.9"
    with pytest.raises(catalog.PlanError, match="fora do catálogo"):
        _derive({"capabilities": capabilities})


def test_at_most_three_variants_in_sequence_from_the_root() -> None:
    parent, seen = PARENT, []
    for n in range(3):
        child, document = derive(
            parent, {"profiles": {"matching_profile": f"{n}" * 64}}, NEW, CHILD_ID, CATALOGS
        )
        seen.append(document)
        parent = plan.parse_plan(child)
    assert {d["root"] for d in seen} == {PARENT.digest}
    assert [d["budget"]["used"] for d in seen] == [1, 2, 3]
    assert parent.document["variant_of"]["digest"] == seen[1]["variant"]["digest"]
    with pytest.raises(catalog.PlanError, match="orçamento de variantes esgotado"):
        _derive({"profiles": {"matching_profile": "9" * 64}}, parent=parent)
    assert _derive(OTHER_MATCHING, parent=plan.parse_plan(child), max_variants=4)


def test_a_document_that_does_not_match_its_plans_is_refused() -> None:
    child, _ = _derive(OTHER_MATCHING)
    other = plan.parse_plan(_derive({"profiles": {"matching_profile": "e" * 64}})[0])
    with pytest.raises(catalog.PlanError, match="não é variante deste plano"):
        variant_document(other, plan.parse_plan(child), NEW, 3)
    forged = copy.deepcopy(child)
    forged["variant_of"]["root"] = "f" * 64
    forged["digest"] = plan.content_digest(forged)
    with pytest.raises(catalog.PlanError, match="outro plano raiz"):
        variant_document(PARENT, plan.parse_plan(forged), NEW, 3)


def test_variant_of_needs_2_4_0_and_a_later_revision() -> None:
    child, _ = _derive(OTHER_MATCHING)
    first = copy.deepcopy(child)
    first["revision"] = 1
    first["digest"] = plan.content_digest(first)
    with pytest.raises(catalog.PlanError, match="revision >= 2"):
        plan.parse_plan(first)
    older = copy.deepcopy(child)
    older["schema_version"] = "2.3.0"
    older["digest"] = plan.content_digest(older)
    with pytest.raises(catalog.PlanError, match="chaves devem ser exatamente"):
        plan.parse_plan(older)
    stored = copy.deepcopy(PARENT.document)
    stored["schema_version"] = "2.3.0"
    stored["digest"] = plan.content_digest(stored)
    assert plan.parse_plan(stored).document["schema_version"] == "2.3.0"
