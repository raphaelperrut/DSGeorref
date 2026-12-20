"""`dsgeorref ops plan-variant` (EPIC-065 Lote 2, ADR-071 D5, REQ-BEX-005).

PLAN --catalog DIR --reason CODE --out DIR [--set KIND=SHA256 ...] [--unset KIND ...]
[--capability REF ...] [--image ID ...] [--max-variants N] [--taxonomy FILE]: a new versioned
attempt of the plan, after its cascade ran. `--set`/`--unset` pin or drop a profile;
`--capability` takes the place of the plan's capability of the same stage; `--image` keeps
only these images of the plan (the ones that failed). The reason is a code of the failure
taxonomy (the official one, or `--taxonomy`). Writes `processing-plan.json` (the variant,
ProcessingPlan 2.4.0) and `plan-variant.json` (plan-variant 1.0.0) in `--out`, which must be
new or empty. Exit 0 written, 3 refused (the domain says why: a technical reason, nothing of
the algorithm changes, the SGV changes, the budget is spent...), 1 unusable input. The
failure taxonomy is BC-012's Published Language: the CLI reads it and passes the `Reason`.
"""

import json
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ...domain.catalog import CapabilityCatalog, PlanError
from ...domain.plan import parse_plan
from ...domain.plan.variants import MAX_VARIANTS, Reason, derive
from ..catalog.loading import load_catalogs
from .commands import UNUSABLE, VARIANT_FILE, read

REFUSED = 2 + 1
PLAN_FILE = "processing-plan.json"


def _pins(sets: Sequence[str], unsets: Sequence[str]) -> dict[str, str | None]:
    pins: dict[str, str | None] = {}
    for item in sets:
        kind, sep, value = item.partition("=")
        if not sep or not kind or not value:
            raise PlanError(f"--set espera TIPO=SHA256: {item}")
        pins[kind.removeprefix("profiles.")] = value
    for kind in unsets:
        pins[kind.removeprefix("profiles.")] = None
    return pins


def _capabilities(
    current: Sequence[str], wanted: Sequence[str], catalog: CapabilityCatalog
) -> list[str]:
    chosen = list(current)
    stage_of = {}
    for ref in current:
        found = catalog.capability(ref)
        stage_of[found.stage if found else ref] = ref
    for ref in wanted:
        capability = catalog.capability(ref)
        if capability is None:
            raise PlanError(f"capability fora do catálogo: {ref}")
        old = stage_of.get(capability.stage)
        if old is None:
            raise PlanError(f"o plano não tem a etapa {capability.stage}")
        chosen[chosen.index(old)] = ref
        stage_of[capability.stage] = ref
    return chosen


def _edits(
    parent: Mapping[str, Any], options: Mapping[str, Any], catalog: CapabilityCatalog
) -> dict[str, Any]:
    edits: dict[str, Any] = {}
    if pins := _pins(options.get("set") or (), options.get("unset") or ()):
        edits["profiles"] = pins
    if wanted := options.get("capability"):
        edits["capabilities"] = _capabilities(parent["capabilities"], wanted, catalog)
    if images := options.get("image"):
        edits["inputs"] = list(images)
    return edits


def _out(path: Path) -> None:
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise PlanError(f"--out precisa ser uma pasta nova ou vazia: {path}")


def variant_file(
    plan: Path, catalog: Path, reason: Reason, options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: out, set, unset, capability, image, max_variants and plan_id (tests)."""
    out = Path(options["out"])
    try:
        stages, capabilities = load_catalogs(catalog)
        parent = parse_plan(read(plan))
        edits = _edits(parent.document, options, capabilities)
        _out(out)
    except PlanError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    try:
        child, document = derive(
            parent,
            edits,
            reason,
            options.get("plan_id") or str(uuid.uuid4()),
            (stages, capabilities),
            options.get("max_variants") or MAX_VARIANTS,
        )
    except PlanError as error:
        return {"ok": False, "refused": [str(error)]}, REFUSED
    out.mkdir(parents=True, exist_ok=True)
    for name, content in ((PLAN_FILE, child), (VARIANT_FILE, document)):
        (out / name).write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return {"ok": True, "plan": str(out / PLAN_FILE), "variant": document}, 0
