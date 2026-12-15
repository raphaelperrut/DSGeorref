"""`dsgeorref ops reference-graph-sensitivity GRAPH_DIR --candidates DIR --verdicts DIR
--profile FILE [--out DIR]` (EPIC-056 Lote 3, ADR-066 D5 and D6, REQ-RMV-003).

The graph is read, refreshed and audited as `reference-graph-check` does. Then, by removal
(domain/graph/sensitivity.py), per component: the articulations (photos whose removal
leaves others without a result), the bridges (each dependent's chosen edge, with what falls
if it goes, and whether it is the dependent's single support) and the alternatives: a
dependent with two or more verified attempts has their divergence measured, without ground
truth, as the largest median distance on the map between where the attempts' homographies
put a grid of points of the photo (the profile's `grid` per side, inset by a tenth).
Above the profile's `max_divergence_m` the attempts contradict each other: with `--out`,
a new graph (its `previous` the old one) splits those dependents off
(`inconsistent_alternatives`) and invalidates what leaned on them. Writes nothing without
`--out`; prints the report (`reference-graph-sensitivity` 1.0.0). Exit 0 no dependent to
split, 3 some to split, 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain.corpus.truth import project
from .checking import load
from .graph_maintenance import GRAPH, load_graph, refreshed

PROFILE_VERSION = "1.0.0"
REPORT_VERSION = "1.0.0"
OK, SPLIT, UNUSABLE = 0, 3, 1
PROFILE_KEYS = {"schema_version", "profile_id", "profile_version", "provisional"}
PROFILE_KEYS |= {"max_divergence_m", "grid"}


def parse_profile(raw: Any) -> g.SensitivityProfile:
    """A `graph-sensitivity-profile` 1.0.0 document (fail-closed)."""
    if not isinstance(raw, Mapping) or set(raw) != PROFILE_KEYS:
        raise g.GraphError("perfil de sensibilidade: campos inesperados")
    if raw["schema_version"] != PROFILE_VERSION:
        raise g.GraphError("perfil de sensibilidade: versão inesperada")
    return g.SensitivityProfile(
        str(raw["profile_id"]),
        str(raw["profile_version"]),
        bool(raw["provisional"]),
        float(raw["max_divergence_m"]),
        int(raw["grid"]),
    )


def _points(candidate: Mapping[str, Any], grid: int) -> np.ndarray:
    width, height = candidate["target"]["width"], candidate["target"]["height"]
    xs = np.linspace(width * 0.1, width * 0.9, grid)
    ys = np.linspace(height * 0.1, height * 0.9, grid)
    return np.array([(x, y) for x in xs for y in ys], float)


def divergence(folder: Path, attempts: Sequence[g.Edge], grid: int) -> float | None:
    """The largest median distance (metres, on the map) between where two verified
    attempts put the same points of the photo; None when an attempt cannot be read."""
    placed = []
    for edge in attempts:
        path = folder / "tentativas" / f"{edge.edge_id}.json"
        if not path.is_file():
            return None
        candidate = load(path, "candidato da tentativa")
        h = np.asarray(candidate["homography"], float)
        placed.append(project(h, _points(candidate, grid)))
    spreads = [float(np.median(np.hypot(*(a - b).T))) for a, b in combinations(placed, 2)]
    return round(max(spreads), 1)


def _measure(
    folder: Path, edges: Sequence[g.Edge], profile: g.SensitivityProfile
) -> dict[str, float | None]:
    verified: dict[str, list[g.Edge]] = {}
    for edge in edges:
        if edge.kind == "intra" and edge.verified:
            verified.setdefault(edge.source, []).append(edge)
    return {
        d: divergence(folder, attempts, profile.grid)
        for d, attempts in sorted(verified.items())
        if len(attempts) >= 2
    }


def _new_graph(
    graph: g.ReferenceGraph, document: Mapping[str, Any], sha: str, split: Any
) -> dict[str, Any]:
    edges, diagnostics = split
    g.check_transition(graph.edges, edges, redone=set())  # only invalidations (ADR-066 D1)
    head = {
        "graph_id": f"{document['graph_id'].split('~')[0]}~{datetime.now(UTC):%Y%m%dT%H%M%SZ}",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": document["run"],
        "previous": {"graph_id": graph.graph_id, "sha256": sha},
    }
    return g.graph_document(head, graph.profile, graph.nodes, edges, diagnostics, graph.searches)


def sensitivity_file(
    folder: Path, folders: tuple[Path, Path], profile_path: Path, out: Path | None = None
) -> tuple[dict[str, Any], int]:
    try:
        profile = parse_profile(load(profile_path, "perfil de sensibilidade"))
        graph, document, sha = load_graph(folder)
        edges, reasons = refreshed(graph, folders, audited=folder)
        found = g.Graphish(graph.nodes, edges, graph.diagnostics, graph.searches)
        measured = _measure(folder, edges, profile)
        analysis = g.analyse(found, measured, profile)
    except (ValueError, OSError, KeyError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report: dict[str, Any] = {
        "schema_version": REPORT_VERSION,
        "ok": not analysis["inconsistent"],
        "graph_id": graph.graph_id,
        "graph_sha256": sha,
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
            "provisional": profile.provisional,
        },
        "changed": reasons,
        **analysis,
        "graph": None,
    }
    if out is not None and analysis["inconsistent"]:
        try:
            fresh = _new_graph(graph, document, sha, g.split(found, analysis["inconsistent"]))
            out.mkdir(parents=True, exist_ok=True)
            (out / GRAPH).write_text(json.dumps(fresh, indent=1) + "\n", encoding="utf-8")
        except (OSError, ValueError) as error:
            return {"ok": False, "problems": [f"grafo novo inutilizável: {error}"]}, UNUSABLE
        report["graph"] = str(out / GRAPH)
    return report, SPLIT if analysis["inconsistent"] else OK
