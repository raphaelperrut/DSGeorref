"""The eligibility planner (EPIC-029 Lote 2, REQ-AI-014, ADR-051).

For every capability of the catalog, before anything runs, the planner decides whether
it is eligible in this context or records why not. The decision is a pure function of
the two catalogs and the context, so it is deterministic: same inputs, same report, same
digest. Each refusal lists every reason that applies, in a fixed order:

1. `stage_not_in_plan`: the plan does not want the capability's stage;
2. `classic_baseline_required`: an AI capability without a typed classic failure
   (classic first, ADR-051);
3. `missing_precondition`: a precondition is neither available evidence nor produced by an
   earlier stage of the plan that has an eligible capability;
4. `profile_not_pinned`: the capability needs a profile the context does not pin;
5. `network_not_allowed`: the capability uses the network and the plan forbids it;
6. `budget_exceeded`: the capability costs more work units per image than the plan has.

Stages are evaluated in catalog order, so an earlier stage's outputs count for a later
stage only when that earlier stage has an eligible capability. A plan stage left without
any eligible capability is reported in `blocked_stages`.
"""

from typing import Any

from ..catalog import Capability, CapabilityCatalog, StageCatalog, digest
from .context import PlanningContext

REPORT_SCHEMA_VERSION = "1.1.0"  # 1.1.0: kind render (EPIC-044)
REASONS = (
    "stage_not_in_plan",
    "classic_baseline_required",
    "missing_precondition",
    "profile_not_pinned",
    "network_not_allowed",
    "budget_exceeded",
)


def _reasons(
    capability: Capability, context: PlanningContext, ahead: set[str]
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if capability.stage not in context.stages:
        found.append({"code": "stage_not_in_plan", "detail": capability.stage})
    missing = [p for p in capability.preconditions if p not in context.evidence | ahead]
    if capability.kind == "ai" and "classic_failure" in missing:
        found.append({"code": "classic_baseline_required", "detail": "classic_failure"})
        missing.remove("classic_failure")
    if missing:
        found.append({"code": "missing_precondition", "detail": ", ".join(missing)})
    kind = capability.profile_kind
    if kind is not None and kind not in context.profiles:
        found.append({"code": "profile_not_pinned", "detail": kind})
    if capability.budget.network and not context.network:
        found.append({"code": "network_not_allowed", "detail": None})
    if capability.budget.work_units_per_item > context.work_units_per_item:
        detail = f"{capability.budget.work_units_per_item} > {context.work_units_per_item}"
        found.append({"code": "budget_exceeded", "detail": detail})
    return found


def eligibility(
    stages: StageCatalog, capabilities: CapabilityCatalog, context: PlanningContext
) -> dict[str, Any]:
    """The eligibility report: one decision per capability, in catalog stage order."""
    ahead: set[str] = set()  # evidence an earlier eligible stage of the plan will produce
    decisions, blocked = [], []
    for stage in stages.stages:
        members = [c for c in capabilities.capabilities if c.stage == stage.stage_id]
        rows = []
        for capability in members:
            reasons = _reasons(capability, context, ahead)
            rows.append(
                {
                    "capability": capability.ref,
                    "stage": capability.stage,
                    "kind": capability.kind,
                    "eligible": not reasons,
                    "reasons": reasons,
                    "eligible_when": capability.eligible_when,
                }
            )
        eligible = [r for r in rows if r["eligible"]]
        if eligible:
            ahead |= set(stage.allowed_outputs)
        elif stage.stage_id in context.stages:
            blocked.append(stage.stage_id)
        decisions += rows
    body = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "stage_catalog": {"version": stages.catalog_version, "sha256": stages.digest},
        "capability_catalog": {
            "version": capabilities.catalog_version,
            "sha256": capabilities.digest,
        },
        "context_sha256": context.digest,
        "decisions": decisions,
        "blocked_stages": blocked,
    }
    return {**body, "sha256": digest(body)}
