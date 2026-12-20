"""Planning against the catalogs (EPIC-029 Lote 3, REQ-UX-002, ADR-051).

`plan_violations` checks a parsed plan against the catalogs it names: the catalogs are the
ones loaded (same version and SHA-256), every capability exists, there is exactly one per
stage and they follow the stage order (two capabilities of one stage are a duplicate mode,
refused), every profile a capability needs is pinned, and none costs more than the budget
or uses a network the plan forbids.

`build_plan` plans a request: it runs the eligibility planner over the request's context,
takes for each wanted stage the capability the request chose or, by default, the first
eligible one in catalog order, and refuses when a stage is blocked or a choice is not
eligible. The plan comes out `validated`, revision 1.

`execution_snapshot` compiles a plan into what the job orchestrator runs (BC-010
ExecutionPlanSnapshot): for every input image, one unit per stage, in stage order.
"""

from collections import Counter
from collections.abc import Mapping
from typing import Any

from ..catalog import Capability, CapabilityCatalog, PlanError, StageCatalog
from ..catalog.fields import keys
from ..planner import eligibility, parse_context
from .model import PLAN_SCHEMA_VERSION, ProcessingPlan, content_digest, parse_plan

REQUEST_SCHEMA_VERSION = "1.3.0"  # 1.3.0: the acquisition policy's pin (EPIC-060)


class Blocked(PlanError):
    """The request is sound, but some wanted stage has no eligible capability to plan."""


REQUEST_KEYS = (
    "schema_version",
    "plan_id",
    "project_id",
    "input_snapshot_id",
    "inputs",
    "quality_profile_id",
    "output_profile_id",
    "choices",
    "context",
)


def plan_violations(
    plan: ProcessingPlan, stages: StageCatalog, capabilities: CapabilityCatalog
) -> list[str]:
    document, out = plan.document, []
    pins = document["catalogs"]
    for name, loaded in (("stage", stages), ("capability", capabilities)):
        if (pins[name]["version"], pins[name]["sha256"]) != (loaded.catalog_version, loaded.digest):
            out.append(f"o plano foi feito com outro catálogo de {name}")
    chosen = [capabilities.capability(ref) for ref in plan.capabilities]
    out += [
        f"capability fora do catálogo: {r}"
        for r, c in zip(plan.capabilities, chosen, strict=True)
        if c is None
    ]
    known = [c for c in chosen if c is not None]
    per_stage = Counter(c.stage for c in known)
    out += [
        f"modo duplicado: mais de uma capability na etapa {s}"
        for s, n in per_stage.items()
        if n > 1
    ]
    order = [stages.position(c.stage) for c in known]
    if order != sorted(order):
        out.append("as capabilities seguem a ordem das etapas")
    for capability in known:
        out += _fits(capability, document)
    return out


def _fits(capability: Capability, document: Mapping[str, Any]) -> list[str]:
    """The plan pins the capability's profile and its budget covers the capability."""
    out, budget, kind = [], document["budgets"], capability.profile_kind
    if kind is not None and kind not in document["profiles"]:
        out.append(f"{capability.ref}: perfil {kind} não fixado")
    if capability.budget.work_units_per_item > budget["work_units_per_item"]:
        out.append(f"{capability.ref}: custa mais que o orçamento")
    if capability.budget.network and not budget["network"]:
        out.append(f"{capability.ref}: usa rede e o plano não permite")
    return out


def _choose(
    report: Mapping[str, Any], wanted: tuple[str, ...], choices: Mapping[str, str]
) -> list[str]:
    chosen, problems = [], []
    for stage in wanted:
        rows = [d for d in report["decisions"] if d["stage"] == stage]
        eligible = [d["capability"] for d in rows if d["eligible"]]
        pick = choices.get(stage)
        if pick is not None and pick not in eligible:
            reasons = next((d["reasons"] for d in rows if d["capability"] == pick), None)
            problems.append(f"{pick} não é elegível na etapa {stage}: {reasons or 'fora da etapa'}")
        elif not eligible:
            problems.append(f"etapa {stage} sem capability elegível")
        else:
            chosen.append(pick or eligible[0])
    if problems:
        raise Blocked("; ".join(problems))
    return chosen


def _sorted_inputs(inputs: Any) -> list[Any]:
    if not isinstance(inputs, list) or any(not isinstance(i, Mapping) for i in inputs):
        raise PlanError("pedido de plano: inputs deve ser uma lista de imagens")
    return sorted(inputs, key=lambda i: str(i.get("asset_id")))


def build_plan(
    request: Mapping[str, Any], stages: StageCatalog, capabilities: CapabilityCatalog
) -> dict[str, Any]:
    """`request`: a plan-request document (plan-request.schema.json)."""
    request = keys(request, REQUEST_KEYS, "pedido de plano")
    if request.get("schema_version") != REQUEST_SCHEMA_VERSION:
        raise PlanError(f"pedido de plano: schema_version deve ser {REQUEST_SCHEMA_VERSION}")
    context = parse_context(request["context"], stages)
    choices = request["choices"]
    if not isinstance(choices, Mapping) or any(s not in context.stages for s in choices):
        raise PlanError("choices só escolhe etapas que o plano quer")
    report = eligibility(stages, capabilities, context)
    document: dict[str, Any] = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "id": request["plan_id"],
        "project_id": request["project_id"],
        "input_snapshot_id": request["input_snapshot_id"],
        "inputs": _sorted_inputs(request["inputs"]),
        "strategy": "classic-first",
        "quality_profile_id": request["quality_profile_id"],
        "output_profile_id": request["output_profile_id"],
        "catalogs": {
            "stage": {"version": stages.catalog_version, "sha256": stages.digest},
            "capability": {"version": capabilities.catalog_version, "sha256": capabilities.digest},
        },
        "capabilities": _choose(report, context.stages, choices),
        "profiles": dict(context.profiles),
        "budgets": {"work_units_per_item": context.work_units_per_item, "network": context.network},
        "eligibility_sha256": report["sha256"],
        "state": "validated",
        "revision": 1,
    }
    document["digest"] = content_digest(document)
    plan = parse_plan(document)
    if problems := plan_violations(plan, stages, capabilities):
        raise PlanError("; ".join(problems))
    return document


def execution_snapshot(
    plan: ProcessingPlan, stages: StageCatalog, capabilities: CapabilityCatalog
) -> dict[str, Any]:
    """What BC-010 runs: per image, one unit per stage, in stage order; never the data."""
    if problems := plan_violations(plan, stages, capabilities):
        raise PlanError("; ".join(problems))
    steps = []
    for ref in plan.capabilities:  # every one exists: plan_violations checked it
        capability = capabilities.capability(ref)
        stage = stages.stage(capability.stage) if capability else None
        if stage is None:
            raise PlanError(f"capability sem etapa: {ref}")
        steps.append((ref, stage.stage_id, stage.resource_class))
    units = [
        {
            "kind": ref,
            "payload_ref": f"processing-plan:{plan.digest}#{stage_id}",
            "resource_class": resource,
            "item": asset_id,
        }
        for asset_id, _sha in plan.inputs
        for ref, stage_id, resource in steps
    ]
    return {"plan_id": plan.document["id"], "version": plan.digest, "units": units}
