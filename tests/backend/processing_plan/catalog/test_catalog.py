"""EPIC-029 Lote 1: canonical stages and capability contracts of the ProcessingPlan
(REQ-AI-008, REQ-AI-010, ADR-051)."""

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RESOURCE_CLASSES as JOBS
from dsgeorref.contexts.processing_plan.adapters.catalog.loading import load_catalogs
from dsgeorref.contexts.processing_plan.domain import catalog

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OFFICIAL = ROOT / "infra/processing-plan"
CONTRACT = ROOT / "contracts/contexts/processing_plan/geo/etapas-e-capabilities"
Doc = dict[str, Any]


def _json(path: Path) -> Doc:
    return json.loads(path.read_text(encoding="utf-8"))


STAGES = _json(OFFICIAL / "stage-catalog.json")
CAPABILITIES = _json(OFFICIAL / "capability-catalog.json")
STAGE_SCHEMA = _json(CONTRACT / "stage-catalog.schema.json")
CAPABILITY_SCHEMA = _json(CONTRACT / "capability-catalog.schema.json")
PARSED_STAGES = catalog.parse_stage_catalog(STAGES)


def _capability(capability_id: str) -> Doc:
    found = next(c for c in CAPABILITIES["capabilities"] if c["capability_id"] == capability_id)
    return copy.deepcopy(found)


def _refused(*capabilities: Doc) -> str:
    """Domain and schema both refuse a catalog holding these capabilities."""
    document = {**CAPABILITIES, "capabilities": list(capabilities)}
    with pytest.raises(catalog.PlanError) as error:
        catalog.parse_capability_catalog(document, PARSED_STAGES)
    return str(error.value)


def test_stage_capability_contract_preconditions_budget_reason() -> None:
    """REQ-AI-008 canonical test: every capability is a versioned contract that declares,
    before anything runs, its stage, preconditions, budget, inputs, outputs and, in
    words, why it is eligible."""
    for schema, document in ((STAGE_SCHEMA, STAGES), (CAPABILITY_SCHEMA, CAPABILITIES)):
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(document, schema)
    stages, capabilities = load_catalogs(OFFICIAL)
    assert [s.stage_id for s in stages.stages] == [
        "reference_search",
        "matching",
        "verification",
        "output",  # catalog 1.1.0 (EPIC-044 Lote 3)
        "provenance",
    ]
    assert set(catalog.RESOURCE_CLASSES) == JOBS  # the job envelope's classes
    assert [c.ref for c in capabilities.capabilities] == [
        "janela-do-manifesto@1.0.0",
        "busca-provavel@1.0.0",
        "busca-espacotemporal@1.0.0",  # catalog 1.3.0 (EPIC-059 Lote 4)
        "classico@1.0.0",
        "ia-lightglue@1.0.0",  # catalog 1.2.0 (EPIC-050 Lote 1)
        "ia-loftr@1.0.0",  # catalog 1.4.0 (EPIC-112 Lote 1)
        "sgv@1.0.0",
        "cog-canonico@1.0.0",
        "proveniencia@1.0.0",
    ]
    for capability in capabilities.capabilities:
        assert stages.stage(capability.stage) is not None
        assert capability.preconditions and set(capability.preconditions) <= set(capability.inputs)
        assert capability.budget.work_units_per_item >= 1
        # only the scene search reaches the network: its catalogues (EPIC-059, ADR-068)
        assert capability.budget.network is (capability.capability_id == "busca-espacotemporal")
        assert capability.eligible_when.strip() and capability.summary.strip()
    assert capabilities.digest == catalog.digest(CAPABILITIES)  # canonical, reproducible
    # Bootstrap and search are capabilities of one stage, never modes of their own.
    kinds = {c.kind: c.stage for c in capabilities.capabilities}
    assert kinds["bootstrap"] == kinds["retrieval"] == "reference_search"
    # A capability without a precondition among its inputs, or without a budget, is refused.
    broken = _capability("classico")
    broken["preconditions"] = ["sheet_prior"]
    assert "pré-condição sheet_prior não é entrada" in _refused(broken)
    broken = _capability("classico")
    del broken["budget"]
    assert "chaves devem ser exatamente" in _refused(broken)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CAPABILITIES, "capabilities": [broken]}, CAPABILITY_SCHEMA)


@pytest.mark.parametrize("output", ["gcp", "homography", "acceptance"])
def test_retrieval_never_generates_gcp_homography_or_acceptance(output: str) -> None:
    """REQ-AI-010 canonical test: retrieval (and bootstrap) only recover or rank reference
    candidates; schema and domain both refuse anything else, wherever the stage is."""
    for capability_id in ("busca-provavel", "janela-do-manifesto"):
        searching = _capability(capability_id)
        searching["outputs"].append(output)
        assert "só recupera ou ranqueia referências" in _refused(searching)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({**CAPABILITIES, "capabilities": [searching]}, CAPABILITY_SCHEMA)
    moved = _capability("busca-provavel")  # even placed where the output is allowed
    moved.update(stage="matching", inputs=["target_image", "reference_candidates"])
    moved.update(preconditions=["reference_candidates"], outputs=["gcp"])
    assert "não gera gcp" in _refused(moved)


def _ai(**changes: Any) -> Doc:
    capability = _capability("classico")
    capability.update(capability_id="matcher-neural", kind="ai", profile_kind=None)
    capability["inputs"] = [*capability["inputs"], "classic_failure"]
    capability["preconditions"] = ["reference_candidates", "classic_failure"]
    capability.update(changes)
    return capability


def test_ai_runs_only_after_a_classic_failure_and_never_accepts() -> None:
    catalog.parse_capability_catalog(
        {**CAPABILITIES, "capabilities": [*CAPABILITIES["capabilities"], _ai()]}, PARSED_STAGES
    )
    assert "falha clássica tipada" in _refused(_ai(preconditions=["reference_candidates"]))
    verdict = _ai(stage="verification", inputs=["homography", "classic_failure"])
    verdict.update(preconditions=["classic_failure"], outputs=["sgv_verdict"])
    assert "IA nunca emite veredito nem aceite" in _refused(verdict)


def test_only_a_verifier_accepts() -> None:
    record = _capability("proveniencia")
    record.update(stage="verification", inputs=["homography"], preconditions=["homography"])
    record["outputs"] = ["acceptance"]
    assert "só um verificador emite aceite" in _refused(record)


def test_only_a_render_makes_a_raster_and_only_of_an_accepted_photo() -> None:
    """Catalog 1.1.0 (EPIC-044 Lote 3): the output stage turns only accepted photos into
    georeferenced rasters, and nothing else makes one."""
    early = _capability("cog-canonico")
    early.update(inputs=["target_image", "homography"], preconditions=["homography"])
    assert "só de uma foto aceita (acceptance)" in _refused(early)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CAPABILITIES, "capabilities": [early]}, CAPABILITY_SCHEMA)
    record = _capability("proveniencia")
    record.update(stage="output", inputs=["acceptance"], preconditions=["acceptance"])
    record["outputs"] = ["georeferenced_raster"]
    assert "só um render produz georeferenced_raster" in _refused(record)


def test_outputs_belong_to_the_stage_and_inputs_come_from_earlier() -> None:
    wrong = _capability("classico")
    wrong["outputs"] = ["sgv_verdict"]
    assert "a etapa matching não produz sgv_verdict" in _refused(wrong)
    early = _capability("busca-provavel")
    early["inputs"] = [*early["inputs"], "homography"]
    assert "a entrada homography não vem de fora nem de uma etapa anterior" in _refused(early)
    unknown = _capability("classico")
    unknown["stage"] = "saida"
    assert "etapa desconhecida: saida" in _refused(unknown)


def test_the_catalogs_are_bound_and_have_no_repeats() -> None:
    assert "capability repetida: classico@1.0.0" in _refused(
        _capability("classico"), _capability("classico")
    )
    other = {**CAPABILITIES, "stage_catalog_version": "2.0.0"}
    with pytest.raises(catalog.PlanError, match=r"feito para o catálogo de etapas 2\.0\.0"):
        catalog.parse_capability_catalog(other, PARSED_STAGES)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s["stages"][1].update(requires=["verification"]), "não vem antes dela"),
        (lambda s: s["stages"][3]["allowed_outputs"].append("gcp"), "mais de uma etapa: gcp"),
        (lambda s: s["stages"].append(copy.deepcopy(s["stages"][0])), "etapa repetida"),
        (lambda s: s["stages"][0].update(resource_class="cluster"), "resource_class"),
        (lambda s: s["stages"][0].update(owner="BC-5"), "owner inválido"),
        (lambda s: s.update(schema_version="2.0.0"), "schema_version"),
    ],
)
def test_a_broken_stage_catalog_fails_closed(change: Any, message: str) -> None:
    document = copy.deepcopy(STAGES)
    change(document)
    with pytest.raises(catalog.PlanError, match=message):
        catalog.parse_stage_catalog(document)
