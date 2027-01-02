"""The heat map of a lot (EPIC-038, ADR-094 D1, D4, D5): `mapa-de-calor.html`, one file that
works offline, drawn from what `ops lot-heat` measured on each photo.

The colours are the same in every lot, and where photos overlap the worst value is on top. What
the page says of a photo is the summary in its `deformation` document: nothing is worked out here.
"""

import json
from collections.abc import Mapping
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.readme import Lot
from dsgeorref.contexts.result_reporting.domain.lot.sections import VERDICTS

VERSION, NAME, HOLE = "1.0.0", "mapa-de-calor.html", "{{FACTS}}"
SHAPE = {
    "area_log_ratio": "área",
    "angle_deviation_deg": "ângulos",
    "side_ratio": "lados",
    "aspect_deviation": "proporção",
    "local_scale_ratio": "escala dentro da foto",
    "anisotropy_p95": "esticamento numa direção",
    "nonaffine_residual_m": "curvatura",
}


def parse(document: Any) -> dict[str, Any]:
    """A `deformation` document whose cells are all there."""
    if document["schema_version"] != VERSION:
        raise ValueError("deformação de outra versão")
    grid, size = document["grid"], document["grid"]["columns"] * document["grid"]["rows"]
    if {len(grid[k]) for k in ("inside", "precision_m", "stretch_pct")} != {size}:
        raise ValueError("deformação com quadros faltando")
    return dict(document)


def figures(document: Mapping[str, Any] | None) -> dict[str, Any]:
    """What the reports of the lot say of a photo; nothing, of one that was not measured."""
    if document is None:
        return {}
    told = document["summary"]
    return {
        "stretch_pct": max(told["stretch_min_pct"], told["stretch_max_pct"], key=abs),
        "worst_m": told["precision_worst_cell_m"],
        "unmeasured_pct": round(100 * told["cells_without_measure"] / told["cells"], 1),
        "warped": bool(document["flags"]),
    }


def _photo(name: str, verdict: str, document: Mapping[str, Any]) -> dict[str, Any]:
    grid = document["grid"]
    return {
        "name": name,
        "verdict": VERDICTS.get(verdict, verdict),
        "orthophoto": document["measured_on"] == "orthophoto",
        "extent": grid["extent"],
        "columns": grid["columns"],
        "rows": grid["rows"],
        "inside": grid["inside"],
        "precision_m": grid["precision_m"],
        "stretch_pct": grid["stretch_pct"],
        "outline": document["outline"],
        "points": document["points"],
        "summary": document["summary"],
        "warped": [SHAPE[f["measure"]] for f in document["flags"]],
    }


def page(lot: Lot, documents: Mapping[str, Mapping[str, Any] | None], template: str) -> str | None:
    """The page, or None when no photo was measured. `documents`: by photo, the delivered ones."""
    measured = {k: d for k, d in documents.items() if d is not None}
    if not measured:
        return None
    breaks = next(iter(measured.values()))["breaks"]
    facts = {
        "title": str(lot.told.get("titulo") or lot.lot_id),
        "breaks": breaks,
        "photos": [
            _photo(p.name, p.verdict, measured[p.name]) for p in lot.photos if p.name in measured
        ],
        "unmeasured": sorted(k for k, d in documents.items() if d is None),
    }
    data = json.dumps(facts, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    before, after = template.split(HOLE)
    return before + data.replace("<", "\\u003c") + after
