"""`dsgeorref ops lot-results` on the BC-012 side (EPIC-057 Lote 2, ADR-067, REQ-BAT-001).

Reads the results of georef-results (`results.json`, image-results 1.1.0: each ImageResult
checked against the taxonomy, and the images told apart as `unreported`), joins what the geo
side gathered of each photo (graph, provisional component, product) and builds the lot result
(lot-results 1.0.0). Writes `lot-results.json` and `lot-results.csv` (one row per photo, the
component's state and the commands of its next steps with the run's folders in place of the
placeholders; formula-like cells prefixed with an apostrophe). The JSON keeps the
placeholders: read back, it is recomputed from its photos.
"""

import csv
import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...domain import lot as lr
from ...domain import results as rs
from ..results.reading import file_sha256, load
from ..taxonomy.loading import official_taxonomy

FILES = ("lot-results.json", "lot-results.csv")
COLUMNS: tuple[str, ...] = (
    *("component_id", "component_status", "image_id", "name", "relative_path", "attempt"),
    *("usable", "origin", "product", "direct_status", "graph_status", "via", "reason"),
    *("next_steps", "commands"),
)
FORMULA = ("=", "+", "-", "@", "\t", "\r")


def read_results(path: Path) -> list[dict[str, Any]]:
    """Each photo of georef-results: image, attempt, its status (or `unreported`) and the code
    of its diagnostic."""
    document = load(path, "resultados por imagem")
    if not isinstance(document, Mapping) or document.get("schema_version") != (
        rs.EXPORT_SCHEMA_VERSION
    ):
        raise lr.LotError(f"resultados: image-results {rs.EXPORT_SCHEMA_VERSION} esperado")
    taxonomy = official_taxonomy()
    found = []
    for raw in document["results"]:
        parsed = rs.parse_result(raw, taxonomy)
        diagnostic = parsed["diagnostic"]
        code = None if diagnostic is None else diagnostic["code"]
        found.append({**parsed, "code": code})
    for apart in document["unreported"]:
        found.append({**apart, "status": "unreported", "code": None})
    return found


def _photo(entry: Mapping[str, Any], view: Mapping[str, Any]) -> lr.Photo:
    attempt = entry["attempt"]
    mine = view["photos"].get(attempt, {})
    photo = lr.Photo(
        image_id=entry["image"]["id"],
        name=entry["image"]["name"],
        relative_path=entry["image"]["relative_path"],
        attempt=attempt,
        direct=entry["status"],
        code=entry["code"],
        graph=mine.get("graph"),
        approved=bool(mine.get("approved", False)),
        via=mine.get("via"),
        graph_reason=mine.get("graph_reason"),
        graph_component=mine.get("graph_component"),
        component=view["component_of"].get(attempt),
    )
    product = view["products"].get(attempt)
    return replace(photo, product=product) if photo.usable and product else photo


def photos(entries: Sequence[Mapping[str, Any]], view: Mapping[str, Any]) -> list[lr.Photo]:
    """The photos of the lot; a graph photo that is not a result of this run is refused."""
    attempts = {e["attempt"] for e in entries}
    if unknown := sorted(set(view["photos"]) - attempts):
        raise lr.LotError(f"o grafo tem fotos fora destes resultados: {', '.join(unknown[:3])}")
    return [_photo(e, view) for e in entries]


def place(text: str, places: Mapping[str, str]) -> str:
    for marker, value in places.items():
        text = text.replace(marker, value)
    return text


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA) else text


def export_csv(document: Mapping[str, Any], places: Mapping[str, str]) -> str:
    """One row per photo, with the commands of its next steps."""
    components = {c["component_id"]: c for c in document["components"]}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in document["photos"]:
        mine = components[row["component_id"]]
        commands = [
            place(s["command"], places)
            for s in mine["next_steps"]
            if s["command"] and s["action"] in row["next_steps"]
            and (row["attempt"] or row["image_id"]) in s["photos"]
        ]  # fmt: skip
        values = [row["component_id"], mine["status"], *(row[k] for k in COLUMNS[2:-2])]
        values += ["; ".join(row["next_steps"]), " | ".join(commands)]
        writer.writerow([_cell(v) for v in values])
    return buffer.getvalue()


def write(out: Path, document: Mapping[str, Any], places: Mapping[str, str]) -> list[str]:
    """The JSON and CSV in `out` (never over existing ones)."""
    out.mkdir(parents=True, exist_ok=True)
    if taken := [n for n in (*FILES, "lot-results.gpkg") if (out / n).exists()]:
        raise FileExistsError(f"já existe em --out: {', '.join(taken)}")
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    (out / FILES[0]).write_text(text, encoding="utf-8")
    (out / FILES[1]).write_text(export_csv(document, places), encoding="utf-8")
    return list(FILES)


def lot_document(
    results: Path, view: Mapping[str, Any], head: Mapping[str, Any], previous: Path | None = None
) -> dict[str, Any]:
    """The lot result of a georef-results file and what the geo side gathered; with
    `previous` (an earlier lot-results.json, or its folder, EPIC-057 Lote 3), what changed
    since it."""
    entries = read_results(results)
    sources = {
        "image_results": {"sha256": file_sha256(results)},
        "graph": view["graph"],
        "components": view["components"],
    }
    found = photos(entries, view)
    if previous is None:
        return lr.build(head, found, sources)
    file = previous / FILES[0] if previous.is_dir() else previous
    earlier = lr.parse_lot(load(file, "resultado do lote anterior"))
    named = {"lot_id": earlier["lot_id"], "sha256": file_sha256(file)}
    return lr.build(head, found, sources, named, lr.changes(earlier, found))


def report(document: Mapping[str, Any], places: Mapping[str, str]) -> dict[str, Any]:
    """What the terminal shows: the lot, each component and the commands to try next."""
    return {
        "ok": True,
        "lot_id": document["lot_id"],
        "status": document["status"],
        "summary": document["summary"],
        "changes": document["changes"],
        "components": [
            {
                "component_id": c["component_id"],
                "status": c["status"],
                "usable": c["usable"],
                "unusable": c["unusable"],
                "next_steps": [
                    {"action": s["action"], "photos": s["photos"],
                     "command": None if s["command"] is None else place(s["command"], places)}
                    for s in c["next_steps"]
                ],
            }
            for c in document["components"]
            if c["status"] != "resolved"
        ],
    }  # fmt: skip
