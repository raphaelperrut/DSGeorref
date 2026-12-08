"""Correct the mask of one target in a masks folder (EPIC-045 Lote 3, REQ-MSK-003).

`dsgeorref ops mask-correct MASKS --target ASSET --correction FILE` applies the operator's
correction to the target's current mask in the folder `ops georef-masks` wrote, writes the
new version to `MASKS/<asset>/v<n>/` (n = 2 for the first correction) and points the
target's row of `masks.json` to it: status `corrected`, the new SHA-256 and shares, and
`history`, the SHA-256 of every earlier version. No version is ever changed or removed;
`ops georef-run --masks` then uses the corrected one and names it (and its corrections)
in run.json and the provenance. Exit 0 written, 3 refused, 1 unusable input.
"""

import json
import os
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from dsgeorref_geo.contexts.georeferencing.adapters.masking.building import file_sha256
from dsgeorref_geo.contexts.georeferencing.adapters.masking.correcting import correct_mask
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg

from ...domain import corpus
from .checking import load
from .masking import SUMMARY, USABLE

OK, REFUSED, UNUSABLE = 0, 3, 1


def _row(summary: Any, target: str) -> dict[str, Any]:
    rows = summary.get("targets", []) if isinstance(summary, dict) else []
    found: dict[str, Any] | None = next((r for r in rows if r.get("asset_id") == target), None)
    if found is None or found.get("status") not in USABLE:
        raise corpus.CorpusError(f"alvo sem máscara utilizável em {SUMMARY}: {target}")
    return found


def _write(path: Path, summary: dict[str, Any]) -> None:
    staging = path.with_suffix(".json.tmp")
    staging.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(staging, path)


def correct_target_file(masks: Path, target: str, correction: Path) -> tuple[dict[str, Any], int]:
    try:
        summary = load(masks / SUMMARY, "resumo das máscaras")
        row = _row(summary, target)
    except corpus.CorpusError as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    current = row.get("folder", target)
    version = len(row.get("history", [])) + 2
    try:
        document = correct_mask(masks / current, correction, masks / target / f"v{version}")
    except hg.GeoreferencingError as error:  # refused: other version, no terrain, outside
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except (OSError, ValueError, RasterioError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    folder = f"{target}/v{version}"
    sha = file_sha256(masks / folder / "analysis-mask.json")
    row.update(
        status="corrected",
        folder=folder,
        sha256=sha,
        areas=document["areas"],
        history=[*row.get("history", []), row["sha256"]],
    )
    _write(masks / SUMMARY, summary)
    return {"ok": True, "target": target, "version": version, **row, "mask": document}, OK
