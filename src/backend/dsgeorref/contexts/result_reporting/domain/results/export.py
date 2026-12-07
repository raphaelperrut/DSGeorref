"""The export of a lot's results to a file (EPIC-030 Lote 3, REQ-EPIC-037).

- JSON, `image-results` 1.0.0: the execution the results came from, the taxonomy version,
  the count per status and one ImageResult per image, ordered by relative path. An image
  appears exactly once.
- CSV: one row per image, the same order, flat columns a spreadsheet opens. A text cell
  that a spreadsheet would read as a formula (`=`, `+`, `-`, `@`, tab, carriage return)
  is written with a leading `'`, so opening the file never runs anything.
"""

import csv
import io
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from .model import STATUSES, ResultError

EXPORT_SCHEMA_VERSION = "1.0.0"
CSV_COLUMNS = (
    "image_id",
    "name",
    "directory",
    "relative_path",
    "image_sha256",
    "status",
    "attempt",
    "code",
    "stage",
    "category",
    "retryability",
    "remediations",
    "summary",
    "candidate_sha256",
    "provenance_sha256",
)
FORMULA = ("=", "+", "-", "@", "\t", "\r")


def export_document(
    taxonomy_version: str, execution: Mapping[str, Any], results: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    ordered = sorted(results, key=lambda r: (r["image"]["relative_path"], r["image"]["id"]))
    ids = [r["image"]["id"] for r in ordered]
    if len(set(ids)) != len(ids):
        raise ResultError("uma imagem aparece mais de uma vez nos resultados")
    counts = Counter(r["status"] for r in ordered)
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "taxonomy_version": taxonomy_version,
        "execution": dict(execution),
        "summary": {"images": len(ordered), **{s: counts.get(s, 0) for s in STATUSES}},
        "results": [dict(r) for r in ordered],
    }


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(FORMULA) else text


def _row(result: Mapping[str, Any]) -> list[str]:
    image, lineage = result["image"], result["lineage"]
    diagnostic = result["diagnostic"] or {}
    values = (
        image["id"],
        image["name"],
        image["directory"],
        image["relative_path"],
        image["sha256"],
        result["status"],
        result["attempt"],
        diagnostic.get("code"),
        diagnostic.get("stage"),
        diagnostic.get("category"),
        diagnostic.get("retryability"),
        ";".join(diagnostic.get("remediations", ())),
        diagnostic.get("summary"),
        lineage["candidate_sha256"],
        lineage["provenance_sha256"],
    )
    return [_cell(v) for v in values]


def export_csv(document: Mapping[str, Any]) -> str:
    """The CSV of an export document, header first."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    writer.writerows(_row(r) for r in document["results"])
    return buffer.getvalue()
