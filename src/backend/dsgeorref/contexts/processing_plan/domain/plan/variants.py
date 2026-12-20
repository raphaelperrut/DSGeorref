"""PlanVariant: a new versioned attempt of a plan (EPIC-065, ADR-071, REQ-BEX-005, ADR-038).

A technical retry runs the same plan again (BC-010, only for `auto_retry` failures). A
variant is a new plan that changes how the failed images are processed, after the cascade
of the plan it varies has run. `derive` makes it from the parent and the edits:

- the reason is a code of the failure taxonomy whose retryability is `new_attempt`
  (an `auto_retry` code is a technical retry; a `never` code no new attempt changes;
  a code outside the taxonomy is refused);
- something of the algorithm changes: capabilities, profiles, budgets or the output
  profile (narrowing the images alone is the same plan run again, refused);
- the SGV never changes: neither the `sgv_profile` pin nor the quality profile;
- the project, the input snapshot and the strategy are the parent's; the images are the
  parent's or some of them (the ones that failed);
- at most `max_variants` variants in sequence from the root plan (revision 1).

The child is revision parent + 1 with `variant_of` (parent and root digests), the current
catalogs and the parent's eligibility report. The `plan-variant` document says the parent,
the child, the root, the reason, each change (before and after) and the budget; it is
recomputed from the two plans, so a document that does not match them is refused.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..catalog import CapabilityCatalog, PlanError, StageCatalog
from .composition import plan_violations
from .model import PLAN_SCHEMA_VERSION, ProcessingPlan, content_digest, parse_plan

VARIANT_SCHEMA_VERSION = "1.0.0"
MAX_VARIANTS = 3  # default of the profile (ADR-071 D4)
EDITABLE = ("capabilities", "profiles", "budgets", "output_profile_id", "inputs")
FROZEN_PINS = ("sgv_profile",)  # the SGV is never relaxed nor swapped (ADR-071 D3)
NOT_ALGORITHM = ("inputs", "catalogs")  # a change of these alone is not a new algorithm


@dataclass(frozen=True)
class Reason:
    code: str
    retryability: str | None  # from the failure taxonomy; None: the code is not in it
    taxonomy_version: str


def _refuse_reason(reason: Reason) -> None:
    if reason.retryability is None:
        raise PlanError(f"motivo {reason.code} fora da taxonomia de falhas")
    if reason.retryability == "auto_retry":
        raise PlanError(f"motivo {reason.code} é retry técnico: o mesmo plano, não variante")
    if reason.retryability != "new_attempt":
        raise PlanError(f"motivo {reason.code}: a taxonomia diz que nova tentativa não muda")


def _flat(document: Mapping[str, Any]) -> dict[str, Any]:
    """The comparable content: nested pins and budgets by field, images by id."""
    out: dict[str, Any] = {}
    for key in ("capabilities", "output_profile_id", "quality_profile_id"):
        out[key] = document[key]
    out["inputs"] = [i["asset_id"] for i in document["inputs"]]
    for group in ("profiles", "budgets", "catalogs"):
        for name, value in document[group].items():
            out[f"{group}.{name}"] = value
    return out


def changes(parent: Mapping[str, Any], child: Mapping[str, Any]) -> list[dict[str, Any]]:
    before, after = _flat(parent), _flat(child)
    return [
        {"field": f, "before": before.get(f), "after": after.get(f)}
        for f in sorted(set(before) | set(after))
        if before.get(f) != after.get(f)
    ]


def _inputs(parent: Mapping[str, Any], wanted: Any) -> list[Any]:
    by_id = {i["asset_id"]: i for i in parent["inputs"]}
    if not isinstance(wanted, list) or not wanted or len(set(wanted)) != len(wanted):
        raise PlanError("a variante precisa de ao menos uma imagem, sem repetir")
    if unknown := [w for w in wanted if w not in by_id]:
        raise PlanError(f"imagem fora do plano original: {', '.join(map(str, unknown))}")
    return [i for i in parent["inputs"] if i["asset_id"] in set(wanted)]


def _apply(parent: Mapping[str, Any], edits: Mapping[str, Any]) -> dict[str, Any]:
    if unknown := sorted(set(edits) - set(EDITABLE)):
        raise PlanError(f"a variante não muda {', '.join(unknown)}")
    child = {k: v for k, v in parent.items() if k not in ("variant_of", "digest")}
    if "capabilities" in edits:
        child["capabilities"] = list(edits["capabilities"])
    if "output_profile_id" in edits:
        child["output_profile_id"] = edits["output_profile_id"]
    for group in ("profiles", "budgets"):
        merged = {**parent[group], **edits.get(group, {})}
        child[group] = {k: v for k, v in merged.items() if v is not None}
    if "inputs" in edits:
        child["inputs"] = _inputs(parent, edits["inputs"])
    return child


def _refuse_changes(found: list[dict[str, Any]]) -> None:
    fields = {c["field"] for c in found}
    if frozen := sorted(fields & {"quality_profile_id", *(f"profiles.{k}" for k in FROZEN_PINS)}):
        raise PlanError(f"a variante não muda o SGV ({', '.join(frozen)})")
    if not fields - set(NOT_ALGORITHM) - {f for f in fields if f.startswith("catalogs.")}:
        raise PlanError("a variante não muda nada do algoritmo: seria o mesmo plano de novo")


def _root(parent: ProcessingPlan) -> str:
    variant_of = parent.document.get("variant_of")
    return str(variant_of["root"]) if variant_of else parent.digest


def derive(
    parent: ProcessingPlan,
    edits: Mapping[str, Any],
    reason: Reason,
    plan_id: str,
    catalogs: tuple[StageCatalog, CapabilityCatalog],
    max_variants: int = MAX_VARIANTS,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The child plan and its `plan-variant` document; PlanError says why not."""
    _refuse_reason(reason)
    revision = int(parent.document["revision"]) + 1
    if revision - 1 > max_variants:
        raise PlanError(f"orçamento de variantes esgotado: {max_variants} a partir do plano raiz")
    stages, capabilities = catalogs
    child = _apply(parent.document, edits)
    child.update(schema_version=PLAN_SCHEMA_VERSION, id=plan_id, state="validated")
    child["catalogs"] = {
        "stage": {"version": stages.catalog_version, "sha256": stages.digest},
        "capability": {"version": capabilities.catalog_version, "sha256": capabilities.digest},
    }
    child["revision"] = revision
    child["variant_of"] = {"digest": parent.digest, "root": _root(parent)}
    child["digest"] = content_digest(child)
    plan = parse_plan(child)
    if problems := plan_violations(plan, stages, capabilities):
        raise PlanError("; ".join(problems))
    return child, variant_document(parent, plan, reason, max_variants)


def _ref(plan: ProcessingPlan) -> dict[str, Any]:
    document = plan.document
    return {"plan_id": document["id"], "digest": plan.digest, "revision": document["revision"]}


def variant_document(
    parent: ProcessingPlan, child: ProcessingPlan, reason: Reason, max_variants: int
) -> dict[str, Any]:
    """What `plan-variant` 1.0.0 says, recomputed from the two plans."""
    variant_of = child.document.get("variant_of")
    if variant_of is None or variant_of["digest"] != parent.digest:
        raise PlanError("o plano não é variante deste plano")
    if variant_of["root"] != _root(parent):
        raise PlanError("a variante aponta para outro plano raiz")
    found = changes(parent.document, child.document)
    _refuse_changes(found)
    return {
        "schema_version": VARIANT_SCHEMA_VERSION,
        "parent": _ref(parent),
        "variant": _ref(child),
        "root": variant_of["root"],
        "reason": {"code": reason.code, "taxonomy_version": reason.taxonomy_version},
        "changes": found,
        "budget": {"max_variants": max_variants, "used": int(child.document["revision"]) - 1},
    }
