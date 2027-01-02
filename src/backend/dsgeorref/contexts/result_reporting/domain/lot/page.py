"""The page of a delivered lot (EPIC-101, asked by the Owner on 23/12/2026): the LEIA-ME.txt
beside it, as something to look at. The same `Lot` feeds both, so they never disagree.

The page is one file that works offline: a template (adapters/lot/page.html) with the facts as
JSON and the LEIA-ME as text. Nothing is worked out in Portuguese twice: what the page writes
about a photo comes from here.
"""

import json
import re
from collections.abc import Mapping, Sequence
from html import escape
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.readme import (
    FILES,
    PROGRAMS,
    UNKNOWN,
    Delivered,
    Lot,
    matchers,
    text,
)

TOLD = {"custody": "custodia", "credit": "credito", "licence": "licenca"}
HOLES = ("{{FACTS}}", "{{README}}")


def _shared(names: Sequence[str]) -> int:
    """How much of the start of every name says nothing: up to a separator, never a whole name."""
    first, last = min(names), max(names)
    if first == last:
        return 0
    size = next(
        (k for k, (a, b) in enumerate(zip(first, last, strict=False)) if a != b), len(first)
    )
    common = first[:size]
    return max(common.rfind("_"), common.rfind(" ")) + 1


def _group(name: str) -> str:
    """The roll or flight line, when the name ends in the number of the photo."""
    found = re.fullmatch(r"(.*?)[ _-]*\d+", name)
    return found.group(1) if found else ""


def _photo(photo: Delivered, skip: int, dates: Mapping[str, Any]) -> dict[str, Any]:
    ratio = photo.inlier_ratio
    return {
        "name": photo.name,
        "label": photo.name[skip:],
        "group": _group(photo.name)[skip:],
        "date": str(dates[photo.name]) if photo.name in dates else None,
        "verdict": photo.verdict,
        "orthophoto": photo.orthophoto,
        "latitude": photo.latitude,
        "longitude": photo.longitude,
        "extent": list(photo.extent),
        "pixel_m": photo.pixel_m,
        "proposed": round(photo.inliers / ratio) if ratio else None,
        "inliers": photo.inliers,
        "points": photo.points,
        "p50_m": photo.p50_m,
        "p95_m": photo.p95_m,
        "relief_m": photo.relief_m,
        "camera_px": photo.camera_px,
        "neighbours_m": photo.neighbours_m,
        "reference": photo.reference,
        "stretch_pct": photo.stretch_pct,
        "worst_m": photo.worst_m,
    }


def facts(lot: Lot) -> dict[str, Any]:
    skip = _shared([p.name for p in lot.photos])
    dates = lot.told.get("datas") or {}
    programs = [["DSGeorref", "AGPL-3.0-or-later"]] + [
        [f"{name} {lot.programs[key]}", license_]
        for key, (name, license_) in PROGRAMS.items()
        if key in lot.programs
    ]
    return {
        "title": str(lot.told.get("titulo") or lot.lot_id),
        "processed": lot.processed,
        "photos": [_photo(p, skip, dates) for p in lot.photos],
        "missing": list(lot.missing),
        "crs": list(lot.crs),
        "references": [dict(r) for r in lot.references],
        "terrain": [dict(t) for t in lot.terrain],
        "packs": [dict(p) for p in lot.packs],
        "programs": programs,
        "neighbours": lot.neighbours,
        "located": lot.located,
        "mosaic": lot.mosaic,
        "history": [dict(r) for r in lot.history],
        "matchers": matchers(lot),
        "files": [list(f) for f in FILES],
        **{key: lot.told.get(name) or UNKNOWN for key, name in TOLD.items()},
    }


def page(lot: Lot, template: str) -> str:
    """The whole page. `<` never leaves the JSON as itself, so no name can close the script."""
    before, middle = template.split(HOLES[1])
    middle, after = middle.split(HOLES[0])
    data = json.dumps(facts(lot), ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return before + escape(text(lot)) + middle + data + after
