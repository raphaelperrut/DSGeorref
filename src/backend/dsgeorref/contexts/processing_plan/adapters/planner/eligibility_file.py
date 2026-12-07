"""`dsgeorref ops plan-eligibility CONTEXT --catalog DIR` (EPIC-029 Lote 2, REQ-AI-014).

Reads the planning context and the stage and capability catalogs of a folder (the
official ones live in `infra/processing-plan/`), runs the eligibility planner and prints
its report. Exit 0 when every stage of the plan has an eligible capability, 3 when some
stage is blocked (the report says why), 1 on unusable input.
"""

import json
from pathlib import Path
from typing import Any

from ...domain.catalog import PlanError
from ...domain.planner import eligibility, parse_context
from ..catalog.loading import load_catalogs

BLOCKED, UNUSABLE = 3, 1


def eligibility_file(context: Path, catalog: Path) -> tuple[dict[str, Any], int]:
    try:
        stages, capabilities = load_catalogs(catalog)
        document = json.loads(context.read_text(encoding="utf-8"))
        report = eligibility(stages, capabilities, parse_context(document, stages))
    except (OSError, ValueError) as error:  # PlanError is a ValueError
        message = (
            str(error) if isinstance(error, PlanError) else f"contexto ilegível: {context.name}"
        )
        return {"ok": False, "problems": [message]}, UNUSABLE
    return report, BLOCKED if report["blocked_stages"] else 0
