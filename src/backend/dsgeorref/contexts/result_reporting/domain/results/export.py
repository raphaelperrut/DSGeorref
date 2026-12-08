"""The export of a lot's results to a file (EPIC-030 Lote 3, REQ-EPIC-037).

- JSON, `image-results` 1.0.0: the execution the results came from, the taxonomy version,
  the count per status, one ImageResult per image, ordered by relative path, and, apart,
  the images that could not be reported (`unreported`: the image, its attempt and the
  problem in words). An image appears exactly once, in one of the two lists, so one
  image that cannot be reported never holds back the rest of the lot.
- CSV: one row per image, both lists in relative-path order, flat columns a spreadsheet
  opens; an unreported image has the status `unreported` and its `problem`. A text cell
  that a spreadsheet would read as a formula (`=`, `+`, `-`, `@`, tab, carriage return)
  is written with a leading `'`, so opening the file never runs anything.
"""

import csv
import io
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from .model import STATUSES, ResultError

EXPORT_SCHEMA_VERSION = "1.1.0"  # 1.1.0: render_provenance_sha256 (EPIC-044)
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
    "render_provenance_sha256",
    "problem",
)
UNREPORTED_KEYS = ("image", "attempt", "problem")
FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _by_path(entry: Mapping[str, Any]) -> tuple[str, str]:
    return entry["image"]["relative_path"], entry["image"]["id"]


def unreported(image: Mapping[str, Any], attempt: str, problem: str) -> dict[str, Any]:
    """An image of the lot whose result could not be built, told apart with its problem."""
    if not problem:
        raise ResultError(f"imagem {image['id']}: falta dizer o problema")
    return {"image": dict(image), "attempt": attempt, "problem": problem}


def export_document(
    taxonomy_version: str,
    execution: Mapping[str, Any],
    results: Sequence[Mapping[str, Any]],
    apart: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    ordered, left = sorted(results, key=_by_path), sorted(apart, key=_by_path)
    ids = [r["image"]["id"] for r in (*ordered, *left)]
    if len(set(ids)) != len(ids):
        raise ResultError("uma imagem aparece mais de uma vez nos resultados")
    if any(set(u) != set(UNREPORTED_KEYS) for u in left):
        raise ResultError(f"imagem não reportada: chaves devem ser {', '.join(UNREPORTED_KEYS)}")
    counts = Counter(r["status"] for r in ordered)
    summary = {s: counts.get(s, 0) for s in STATUSES}
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "taxonomy_version": taxonomy_version,
        "execution": dict(execution),
        "summary": {"images": len(ids), **summary, "unreported": len(left)},
        "results": [dict(r) for r in ordered],
        "unreported": [dict(u) for u in left],
    }


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(FORMULA) else text


def _row(result: Mapping[str, Any]) -> list[str]:
    if "problem" in result:  # an image told apart
        image = result["image"]
        keys = ("id", "name", "directory", "relative_path", "sha256")
        apart = [*(image[k] for k in keys), "unreported", result["attempt"]]
        return [_cell(v) for v in apart] + [""] * 9 + [_cell(result["problem"])]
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
        lineage["render_provenance_sha256"],
        None,
    )
    return [_cell(v) for v in values]


def export_csv(document: Mapping[str, Any]) -> str:
    """The CSV of an export document, header first."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    entries = sorted((*document["results"], *document["unreported"]), key=_by_path)
    writer.writerows(_row(r) for r in entries)
    return buffer.getvalue()
