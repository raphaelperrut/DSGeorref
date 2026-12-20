"""`dsgeorref ops plan-create` and `ops plan-show` (EPIC-029 Lote 3, REQ-UX-002).

`plan_create_file` plans a plan-request against the catalogs of a folder and prints the
ProcessingPlan 2.0.0: exit 0 planned, 3 some wanted stage has no eligible capability (or
the chosen one is not eligible), 1 unusable input. `plan_show_file` reads a plan, checks it
against the catalogs and prints it with the execution snapshot the job orchestrator runs:
exit 0 sound, 1 unusable or inconsistent. Since EPIC-065 (ADR-071) a variant also shows its
lineage, and `--parent PLAN` checks its `plan-variant.json` against the two plans.
"""

import json
from pathlib import Path
from typing import Any

from ...domain.catalog import PlanError
from ...domain.plan import Blocked, ProcessingPlan, build_plan, execution_snapshot, parse_plan
from ...domain.plan.variants import Reason, variant_document
from ..catalog.loading import load_catalogs

BLOCKED, UNUSABLE = 3, 1
VARIANT_FILE = "plan-variant.json"


def read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PlanError(f"arquivo ilegível: {path.name}") from error


def plan_create_file(request: Path, catalog: Path) -> tuple[dict[str, Any], int]:
    try:
        stages, capabilities = load_catalogs(catalog)
        return build_plan(read(request), stages, capabilities), 0
    except Blocked as error:
        return {"ok": False, "problems": [str(error)]}, BLOCKED
    except PlanError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE


def _lineage(plan: Path, parsed: ProcessingPlan, parent: Path | None) -> dict[str, Any] | None:
    """EPIC-065 (ADR-071 D5): where a variant comes from. Its `plan-variant.json`, next to it,
    is shown; with the parent plan, it is recomputed and must match."""
    variant_of = parsed.document.get("variant_of")
    if variant_of is None:
        if parent is not None:
            raise PlanError("--parent só vale para uma variante")
        return None
    lineage: dict[str, Any] = {
        "revision": parsed.document["revision"],
        "variant_of": variant_of["digest"],
        "root": variant_of["root"],
        "variants_in_sequence": int(parsed.document["revision"]) - 1,
    }
    beside = plan.parent / VARIANT_FILE
    if beside.is_file():
        lineage["plan_variant"] = read(beside)
    if parent is not None:
        stored = lineage.get("plan_variant")
        if not isinstance(stored, dict):
            raise PlanError(f"falta o {VARIANT_FILE} ao lado da variante")
        reason = Reason(
            stored["reason"]["code"], "new_attempt", stored["reason"]["taxonomy_version"]
        )
        budget = stored["budget"]["max_variants"]
        if variant_document(parse_plan(read(parent)), parsed, reason, budget) != stored:
            raise PlanError(f"o {VARIANT_FILE} não confere com os dois planos")
        lineage["checked_against_parent"] = True
    return lineage


def plan_show_file(
    plan: Path, catalog: Path, parent: Path | None = None
) -> tuple[dict[str, Any], int]:
    try:
        stages, capabilities = load_catalogs(catalog)
        parsed = parse_plan(read(plan))
        snapshot = execution_snapshot(parsed, stages, capabilities)
        lineage = _lineage(plan, parsed, parent)
    except (PlanError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    report = {"plan": dict(parsed.document), "execution": snapshot}
    return report if lineage is None else {**report, "lineage": lineage}, 0
