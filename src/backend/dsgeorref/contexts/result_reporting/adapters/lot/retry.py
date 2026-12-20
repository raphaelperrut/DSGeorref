"""`dsgeorref ops lot-retry` (EPIC-057 Lote 3, ADR-067 D5, REQ-BAT-001): which photos of a lot
result to try again, and how.

LOT_RESULTS (a lot-results.json, or the folder that holds one) [--component ID ...]
[--state partial|unresolved ...] [--reason R ...] [--graph DIR]: the photos that are not usable
(a usable photo is never redone), in the components given, in components in the states given
and with the reasons given (a reason matches itself and the reasons that start with it and a
colon: `evidence_mismatch` takes `evidence_mismatch:pose`); each kind of filter narrows, the
values of one kind add up. For the subset: its photos, the next steps of the catalog with the
commands (the graph's folder in place of `<GRAFO>` when given) and, for the photos the graph
left without a result, the retry of the graph for them alone (`reference-graph --previous
--photos`, which keeps everything else as it was) and, since EPIC-065, the PlanVariants for
the photos whose failure code asks for another algorithm (`plan_variants`). Writes nothing.
Exit 0 a subset, 3 nothing to try again, 1 unusable lot result.
"""

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from ...domain import lot as lr
from ...domain.taxonomy import Entry, Taxonomy
from ..results.reading import Unusable, file_sha256, load
from ..taxonomy.loading import official_taxonomy

NOTHING, UNUSABLE = 3, 1
FILE = "lot-results.json"


def _matches(reason: str, wanted: Collection[str]) -> bool:
    return any(reason == w or reason.startswith(w + ":") for w in wanted)


def select(
    document: Mapping[str, Any],
    components: Collection[str] = (),
    states: Collection[str] = (),
    reasons: Collection[str] = (),
) -> list[dict[str, Any]]:
    """The photos to try again: not usable, and in what the filters give."""
    state = {c["component_id"]: c["status"] for c in document["components"]}
    return [
        row
        for row in document["photos"]
        if not row["usable"]
        and (not components or row["component_id"] in components)
        and (not states or state[row["component_id"]] in states)
        and (not reasons or _matches(row["reason"], reasons))
    ]


def steps(rows: Sequence[Mapping[str, Any]], graph: str | None) -> list[dict[str, Any]]:
    """The catalog's next steps of the subset, each action once with its photos."""
    needing: dict[str, list[str]] = {}
    for row in rows:
        for action in row["next_steps"]:
            needing.setdefault(action, []).append(row["attempt"] or row["image_id"])
    found = []
    for action, photos in needing.items():
        command = lr.command(action, photos)
        if command is not None and graph is not None:
            command = command.replace("<GRAFO>", graph)
        found.append({"action": action, "description": lr.ACTIONS[action][0],
                      "photos": photos, "command": command})  # fmt: skip
    return found


def _graph_retry(rows: Sequence[Mapping[str, Any]], graph: str | None) -> str | None:
    """The retry of the graph for the photos it left without a result, alone."""
    redo = [r["attempt"] for r in rows if r["graph_status"] == "unresolved"]
    again = lr.command("redo", redo) if redo else None
    return again if graph is None or again is None else again.replace("<GRAFO>", graph)


VARIANT = (
    "ops plan-variant <PLANO> --catalog <CATALOGO> --reason {code} --out <NOVO_PLANO> "
    "--set <TIPO>=<SHA256> {images}"
)
TAXONOMY_REASONS = ("sgv_rejected", "failed")  # reasons that carry a failure code


def _entry(reason: str, taxonomy: Taxonomy) -> Entry | None:
    """`failed:<code>` carries the taxonomy code; `sgv_rejected:<code>` the SGV's own code
    (BC-007, e.g. insufficient_evidence), found through the taxonomy's source."""
    kind, _, code = reason.partition(":")
    if kind not in TAXONOMY_REASONS:
        return None
    return taxonomy.entry(code) or (taxonomy.of("BC-007", code) if kind == "sgv_rejected" else None)


def variants(rows: Sequence[Mapping[str, Any]], taxonomy: Taxonomy) -> list[dict[str, Any]]:
    """EPIC-065 (ADR-071 D5a): the photos whose failure asks for another algorithm (a code
    the taxonomy says only a new attempt changes), one PlanVariant per code, after the cascade
    ran. A code whose retryability is auto_retry or never, or a reason with no code, gets none.
    """
    by_code: dict[str, list[str]] = {}
    for row in rows:
        entry = _entry(row["reason"], taxonomy)
        if entry is not None and entry.retryability == "new_attempt":
            by_code.setdefault(entry.code, []).append(row["image_id"])
    return [
        {
            "reason": code,
            "photos": photos,
            "description": "criar uma variante do plano: outro algoritmo para estas fotos",
            "command": VARIANT.format(code=code, images=" ".join(f"--image {p}" for p in photos)),
        }
        for code, photos in by_code.items()
    ]


def retry_file(path: Path, filters: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`filters`: components, states, reasons (collections) and graph (a folder or None)."""
    file = path / FILE if path.is_dir() else path
    try:
        document = lr.parse_lot(load(file, "resultado do lote"))
    except (Unusable, lr.LotError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"resultado do lote inutilizável: {error}"]}, UNUSABLE
    wanted = [filters.get(k) or () for k in ("components", "states", "reasons")]
    rows = select(document, *wanted)
    graph = None if filters.get("graph") is None else str(filters["graph"])
    report = {
        "ok": True,
        "lot_id": document["lot_id"],
        "lot_sha256": file_sha256(file),
        "status": document["status"],
        "selected": len(rows),
        "photos": [
            {k: r[k] for k in ("image_id", "attempt", "component_id", "reason", "next_steps")}
            for r in rows
        ],
        "steps": steps(rows, graph),
        "graph_retry": _graph_retry(rows, graph),
        "plan_variants": variants(rows, official_taxonomy()),
    }
    return report, 0 if rows else NOTHING
