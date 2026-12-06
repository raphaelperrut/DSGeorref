"""`dsgeorref ops provenance-check DIR [--assets FILE]` (EPIC-026 Lote 2, REQ-ART-001).

Reads every `*.json` in DIR as a provenance document (contract 1.0.0) and the project's
known assets (`assets.schema.json` 1.0.0), then checks the lineage across all of them
(domain/provenance/lineage.py). Without `--assets`, an input that names an asset cannot
be checked and is a problem: nothing is taken on trust. Prints the graph (per set: parent
sets, assets, external sources, status and the document's SHA-256) and the problems.
Exit 0 consistent; 3 some document is unreadable or the lineage is broken; 1 the folder or
the assets file cannot be used. Needs no configuration, database or token.
"""

import json
from pathlib import Path
from typing import Any

from ...domain import provenance as prov
from ...domain.provenance.fields import HEX64, IDENT, keys, listed, text

OK, PROBLEMS, UNUSABLE = 0, 3, 1
ASSETS_VERSION = "1.0.0"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_assets(path: Path) -> list[prov.Asset]:
    w = "assets"
    document = keys(_json(path), ("schema_version", "assets"), w)
    if document["schema_version"] != ASSETS_VERSION:
        raise prov.ProvenanceError(f"{w}: schema_version deve ser {ASSETS_VERSION}")
    assets = []
    for raw in listed(document, "assets", w):
        a = keys(raw, ("id", "project", "sha256"), w)
        assets.append(
            prov.Asset(text(a, "id", w), text(a, "project", w, IDENT), text(a, "sha256", w, HEX64))
        )
    if len({a.id for a in assets}) != len(assets):
        raise prov.ProvenanceError(f"{w}: ids repetidos")
    return assets


def _row(name: str, node: prov.Node) -> dict[str, Any]:
    p = node.provenance
    return {
        "artifact_set": name,
        "project": p.project,
        "operation": p.operation,
        "status": p.status,
        "retention": p.retention,
        "sha256": p.sha256,
        "parent_sets": node.parent_sets,
        "assets": node.assets,
        "external": node.external,
    }


def check_folder(folder: Path, assets_path: Path | None = None) -> tuple[dict[str, Any], int]:
    try:
        files = sorted(folder.glob("*.json"))
        if not files:
            raise prov.ProvenanceError(f"nenhum documento de proveniência em {folder}")
        assets = read_assets(assets_path) if assets_path else []
    except (OSError, ValueError) as error:  # ProvenanceError is a ValueError
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    records, problems = [], []
    for path in files:
        try:
            records.append(prov.parse_provenance(_json(path)))
        except (OSError, ValueError) as error:
            problems.append(f"{path.name}: {error}")
    nodes, broken = prov.check_lineage(records, assets)
    if assets_path is None and any(n.assets for n in nodes.values()):
        broken.append("há entradas de assets e nenhum --assets para conferi-las")
    problems += broken
    report = {
        "ok": not problems,
        "documents": len(files),
        "artifact_sets": [_row(name, node) for name, node in sorted(nodes.items())],
        "problems": problems,
    }
    return report, OK if not problems else PROBLEMS
