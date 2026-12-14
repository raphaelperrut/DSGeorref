"""The reference graph against the corpus ground truth (EPIC-053 Lote 4, ADR-063).

`ops georef-evaluate ... --verdicts DIR --graph DIR` adds what the graph made of each
positive pair with ground truth, checked against the candidates and verdicts as they are
now: its status (seed, dependent through which seed, or unresolved with the reason) and,
for a recovered photo, the error of its own homography from the chosen attempt
(`graph_rmse_m`, next to the direct candidate's `rmse_m`). Each split's summary gets
`graph`: how many photos are usable before (accepted by the SGV) and after the graph
(seeds and recovered), the reasons of the rest, and the median error of seeds and of
recovered photos (through the graph and as their direct candidate was).
A benchmark for development, not a verdict.
"""

import math
from collections.abc import Mapping
from pathlib import Path
from statistics import median
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain.corpus.evaluation import _errors
from ...domain.corpus.gcp import GcpFile
from ...domain.corpus.records import Manifest
from ...domain.corpus.report import target_splits
from .checking import load
from .graph_maintenance import load_graph, refreshed


def _median(values: list[Any]) -> float | None:
    finite = [v for v in values if v is not None and math.isfinite(v)]
    return round(median(finite), 1) if finite else None


def graph_summary(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    mine = [r for r in rows if "graph" in r]
    status = [r["graph"]["status"] for r in mine]
    reasons: dict[str, int] = {}
    for r in mine:
        if r["graph"]["reason"]:
            reasons[r["graph"]["reason"]] = reasons.get(r["graph"]["reason"], 0) + 1
    seeds = [r for r in mine if r["graph"]["status"] == "seed"]
    recovered = [r for r in mine if r["graph"]["status"] == "dependent"]
    return {
        "photos": len(mine),
        "usable_before": sum(r.get("verdict") == "accepted" for r in mine),
        "usable_after": status.count("seed") + status.count("dependent"),
        "seeds": status.count("seed"),
        "approved": sum(bool(r["graph"].get("approved")) for r in seeds),
        "recovered": status.count("dependent"),
        "unresolved": status.count("unresolved"),
        "unresolved_reasons": reasons,
        "median_rmse_m": {
            "seeds": _median([r.get("rmse_m") for r in seeds]),
            "recovered_through_graph": _median([r.get("graph_rmse_m") for r in recovered]),
            "recovered_direct": _median([r.get("rmse_m") for r in recovered]),
        },
    }


def _recovered(row: dict[str, Any], gcp: GcpFile, path: Path) -> list[str]:
    """The error of a recovered photo's own homography (its chosen attempt)."""
    try:
        candidate = load(path, "candidato da tentativa")
        points = [(x, y, e, n) for _, x, y, e, n in gcp.points]
        errors = _errors(candidate["homography"], points)
    except (OSError, ValueError, KeyError) as error:
        return [f"{row['pair_id']}: grafo: {error}"]
    row["graph_rmse_m"], row["graph_median_m"] = errors["rmse_m"], errors["median_m"]
    return []


def _splits(report: dict[str, Any], manifest: Manifest) -> None:
    pairs = {p.pair_id: p for p in manifest.pairs}
    split_of = target_splits(manifest)
    for name, split in report["splits"].items():
        mine = [
            r for r in report["pairs"] if split_of.get(pairs[r["pair_id"]].target_asset_id) == name
        ]
        split["summary"]["graph"] = graph_summary(mine)


def add_graph(
    report: dict[str, Any],
    manifest: Manifest,
    gcps: Mapping[str, GcpFile],
    folders: tuple[Path, Path, Path],  # candidates, verdicts, graph
) -> list[str]:
    graph, _, _ = load_graph(folders[2])
    edges, _ = refreshed(graph, (folders[0], folders[1]))
    resolution = g.resolve(graph.nodes, edges, graph.diagnostics, graph.searches)
    chosen = {e.source: e for e in edges if e.kind == "intra" and e.chosen and e.verified}
    approved = {n.node_id for n in graph.nodes if n.approval is not None}
    pairs = {p.pair_id: p for p in manifest.pairs}
    problems = []
    for row in report["pairs"]:
        pair = pairs[row["pair_id"]]
        if pair.kind != "positive" or row["pair_id"] not in resolution:
            continue
        row["graph"] = {**resolution[row["pair_id"]], "approved": row["pair_id"] in approved}
        edge = chosen.get(row["pair_id"])
        gcp = gcps.get(pair.gcp_set_id or "")
        if row["graph"]["status"] == "dependent" and gcp is not None and edge is not None:
            problems += _recovered(row, gcp, folders[2] / "tentativas" / f"{edge.edge_id}.json")
    _splits(report, manifest)
    return problems
