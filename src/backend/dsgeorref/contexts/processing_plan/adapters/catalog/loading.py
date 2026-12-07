"""Reads the official stage and capability catalogs from a folder (EPIC-029 Lote 1).

The official catalogs live in the repository at `infra/processing-plan/`:
`stage-catalog.json` and `capability-catalog.json`. Both are parsed fail-closed and the
capability catalog is checked against the stage catalog it names.
"""

import json
from pathlib import Path
from typing import Any

from ...domain.catalog import (
    CapabilityCatalog,
    PlanError,
    StageCatalog,
    parse_capability_catalog,
    parse_stage_catalog,
)

STAGES, CAPABILITIES = "stage-catalog.json", "capability-catalog.json"


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PlanError(f"catálogo ilegível: {path.name}") from error


def load_catalogs(folder: Path) -> tuple[StageCatalog, CapabilityCatalog]:
    stages = parse_stage_catalog(_read(folder / STAGES))
    return stages, parse_capability_catalog(_read(folder / CAPABILITIES), stages)
