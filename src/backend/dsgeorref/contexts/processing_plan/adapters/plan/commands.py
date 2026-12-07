"""`dsgeorref ops plan-create` and `ops plan-show` (EPIC-029 Lote 3, REQ-UX-002).

`plan_create_file` plans a plan-request against the catalogs of a folder and prints the
ProcessingPlan 2.0.0: exit 0 planned, 3 some wanted stage has no eligible capability (or
the chosen one is not eligible), 1 unusable input. `plan_show_file` reads a plan, checks it
against the catalogs and prints it with the execution snapshot the job orchestrator runs:
exit 0 sound, 1 unusable or inconsistent.
"""

import json
from pathlib import Path
from typing import Any

from ...domain.catalog import PlanError
from ...domain.plan import Blocked, build_plan, execution_snapshot, parse_plan
from ..catalog.loading import load_catalogs

BLOCKED, UNUSABLE = 3, 1


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PlanError(f"arquivo ilegível: {path.name}") from error


def plan_create_file(request: Path, catalog: Path) -> tuple[dict[str, Any], int]:
    try:
        stages, capabilities = load_catalogs(catalog)
        return build_plan(_read(request), stages, capabilities), 0
    except Blocked as error:
        return {"ok": False, "problems": [str(error)]}, BLOCKED
    except PlanError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE


def plan_show_file(plan: Path, catalog: Path) -> tuple[dict[str, Any], int]:
    try:
        stages, capabilities = load_catalogs(catalog)
        parsed = parse_plan(_read(plan))
        snapshot = execution_snapshot(parsed, stages, capabilities)
    except PlanError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    return {"plan": dict(parsed.document), "execution": snapshot}, 0
