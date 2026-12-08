"""EPIC-029 Lote 3: the ProcessingPlan 2.0.0 (REQ-UX-002) composes one capability per stage,
round-trips losslessly and compiles into what the job orchestrator runs."""

import copy
import io
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import jsonschema
import pytest
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref.contexts.processing_plan.adapters.catalog.loading import load_catalogs
from dsgeorref.contexts.processing_plan.domain import catalog, plan

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
OFFICIAL = ROOT / "infra/processing-plan"
CONTRACT = ROOT / "contracts/contexts/processing_plan/geo/etapas-e-capabilities"
PLAN_SCHEMA = ROOT / "contracts/domain/processing-plan.schema.json"
Doc = dict[str, Any]
STAGES, CAPABILITIES = load_catalogs(OFFICIAL)


def _json(path: Path) -> Doc:
    return json.loads(path.read_text(encoding="utf-8"))


REQUEST = _json(CONTRACT / "examples/plan-request.example.json")
EXAMPLE = _json(CONTRACT / "examples/processing-plan.example.json")


def _build(request: Doc) -> Doc:
    return plan.build_plan(request, STAGES, CAPABILITIES)


def _resealed(document: Doc) -> Doc:
    """A plan someone edited and re-digested: the shape passes, the catalogs decide."""
    document = copy.deepcopy(document)
    document["digest"] = plan.content_digest(document)
    return document


def _violations(document: Doc) -> list[str]:
    return plan.plan_violations(plan.parse_plan(document), STAGES, CAPABILITIES)


def test_no_duplicate_modes_processing_plan_roundtrip() -> None:
    """REQ-UX-002 canonical test: bootstrap, search and AI are capabilities composed in a
    versioned plan, one per stage, never duplicate modes; the plan round-trips losslessly."""
    for schema, document in (
        (CONTRACT / "plan-request.schema.json", REQUEST),
        (PLAN_SCHEMA, EXAMPLE),
    ):
        jsonschema.Draft202012Validator.check_schema(_json(schema))
        jsonschema.validate(document, _json(schema))
    built = _build(REQUEST)
    assert built == EXAMPLE
    assert built["capabilities"] == [
        "busca-provavel@1.0.0",
        "classico@1.0.0",
        "sgv@1.0.0",
        "cog-canonico@1.0.0",  # the output stage, catalog 1.1.0 (EPIC-044 Lote 3)
        "proveniencia@1.0.0",
    ]
    assert built["state"] == "validated" and built["revision"] == 1
    # Lossless round trip: what is read is what is written, byte for byte canonically.
    parsed = plan.parse_plan(json.loads(json.dumps(built)))
    assert dict(parsed.document) == built and _violations(built) == []
    assert catalog.digest(parsed.document) == catalog.digest(built)
    # Reproducible: another plan id or input order plans the same content digest.
    other = copy.deepcopy(REQUEST)
    other.update(plan_id="0193b1a0-0000-7000-8000-0000000000ff", inputs=REQUEST["inputs"][::-1])
    again = _build(other)
    assert again["digest"] == built["digest"] and again["id"] != built["id"]
    # No duplicate modes: the bootstrap and the search are two ways of one stage.
    duplicated = copy.deepcopy(built)
    duplicated["capabilities"].insert(0, "janela-do-manifesto@1.0.0")
    assert "modo duplicado: mais de uma capability na etapa reference_search" in _violations(
        _resealed(duplicated)
    )
    repeated = _resealed({**built, "capabilities": [*built["capabilities"], "sgv@1.0.0"]})
    with pytest.raises(catalog.PlanError, match="capability repetida"):
        plan.parse_plan(repeated)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(repeated, _json(PLAN_SCHEMA))


def test_a_stage_choice_must_be_eligible() -> None:
    bootstrap = copy.deepcopy(REQUEST)
    bootstrap["choices"] = {"reference_search": "janela-do-manifesto@1.0.0"}
    with pytest.raises(plan.Blocked, match="não é elegível na etapa reference_search"):
        _build(bootstrap)
    bootstrap["context"]["evidence"].append("approximate_location")
    assert _build(bootstrap)["capabilities"][0] == "janela-do-manifesto@1.0.0"
    blocked = copy.deepcopy(REQUEST)
    blocked["context"]["evidence"] = ["target_image", "reference_raster"]
    with pytest.raises(plan.Blocked, match="etapa reference_search sem capability elegível"):
        _build(blocked)
    elsewhere = copy.deepcopy(REQUEST)
    elsewhere["choices"] = {"matching": "busca-provavel@1.0.0"}
    with pytest.raises(plan.Blocked, match="fora da etapa"):
        _build(elsewhere)


def test_a_plan_without_some_stages_composes_only_those() -> None:
    partial = copy.deepcopy(REQUEST)
    partial["context"]["stages"] = ["reference_search", "matching"]
    assert _build(partial)["capabilities"] == ["busca-provavel@1.0.0", "classico@1.0.0"]


def test_the_execution_snapshot_is_what_the_jobs_run() -> None:
    snapshot = plan.execution_snapshot(plan.parse_plan(EXAMPLE), STAGES, CAPABILITIES)
    job_plan = Plan(
        plan_id=UUID(snapshot["plan_id"]),
        version=snapshot["version"],
        units=tuple(UnitSpec(**unit) for unit in snapshot["units"]),
    )
    chains = job_plan.items()
    assert [key for key, _ in chains] == sorted(i["asset_id"] for i in EXAMPLE["inputs"])
    for _key, units in chains:
        assert [u.kind for u in units] == EXAMPLE["capabilities"]
        assert {u.resource_class for u in units} == {"standard", "batch"}  # output is batch
        assert all(u.payload_ref.startswith(f"processing-plan:{EXAMPLE['digest']}#") for u in units)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["catalogs"]["capability"].update(sha256="e" * 64), "outro catálogo"),
        (lambda d: d["profiles"].pop("matching_profile"), "perfil matching_profile não fixado"),
        (lambda d: d["budgets"].update(work_units_per_item=3), "custa mais que o orçamento"),
        (lambda d: d["capabilities"].reverse(), "ordem das etapas"),
        (lambda d: d["capabilities"].append("neural@1.0.0"), "fora do catálogo: neural@1.0.0"),
    ],
)
def test_a_plan_inconsistent_with_the_catalogs_is_refused(change: Any, message: str) -> None:
    document = copy.deepcopy(EXAMPLE)
    change(document)
    assert any(message in v for v in _violations(_resealed(document)))
    with pytest.raises(catalog.PlanError, match="digest não confere"):
        plan.parse_plan(document)  # edited without re-digesting: refused at once


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("schema_version", "1.0.0"),
        ("strategy", "ai-first"),
        ("state", "running"),
        ("revision", 0),
        ("inputs", []),
        ("id", "not-a-uuid"),
    ],
)
def test_a_malformed_plan_fails_closed(key: str, value: Any) -> None:
    document = _resealed({**EXAMPLE, key: value})
    with pytest.raises(catalog.PlanError):
        plan.parse_plan(document)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, _json(PLAN_SCHEMA))


def _cli(*argv: str) -> tuple[int, Doc]:
    out, err = io.StringIO(), io.StringIO()
    code = main.main(
        ["ops", *argv, "--catalog", str(OFFICIAL)], {"DSGEOREF_LANGUAGE": "pt-BR"}, out, err
    )
    return code, json.loads(out.getvalue())


def test_ops_plan_create_and_show(tmp_path: Path) -> None:
    code, created = _cli("plan-create", str(CONTRACT / "examples/plan-request.example.json"))
    assert code == 0 and created == EXAMPLE
    saved = tmp_path / "plano.json"
    saved.write_text(json.dumps(created), encoding="utf-8")
    code, shown = _cli("plan-show", str(saved))
    assert code == 0 and shown["plan"] == EXAMPLE and len(shown["execution"]["units"]) == 10
    blocked = copy.deepcopy(REQUEST)
    blocked["context"]["budget"]["work_units_per_item"] = 3
    path = tmp_path / "pedido.json"
    path.write_text(json.dumps(blocked), encoding="utf-8")
    code, report = _cli("plan-create", str(path))
    assert code == 3 and "matching sem capability elegível" in report["problems"][0]
    saved.write_text(json.dumps({**created, "revision": 2}), encoding="utf-8")
    code, report = _cli("plan-show", str(saved))
    assert code == 0  # revision is outside the content digest
    saved.write_text(json.dumps({**created, "strategy": "outra"}), encoding="utf-8")
    code, report = _cli("plan-show", str(saved))
    assert code == 1 and report["ok"] is False
