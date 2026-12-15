"""The reference graph against the corpus ground truth (EPIC-053 Lote 4, ADR-063).

`ops georef-evaluate ... --verdicts DIR --graph DIR` adds what the graph made of each
positive pair with ground truth, checked against the candidates and verdicts as they are
now: its status (seed, dependent through which seed, or unresolved with the reason) and,
for a recovered photo, the error of its own homography from the chosen attempt
(`graph_rmse_m`, next to the direct candidate's `rmse_m`). Each split's summary gets
`graph`: how many photos are usable before (accepted by the SGV) and after the graph
(seeds and recovered), the reasons of the rest, and the median error of seeds and of
recovered photos (through the graph and as their direct candidate was).
EPIC-055 Lote 5 (ADR-065, D7, D9): a recovered photo's row says at which hop and whether
through a mosaic; each split's `graph` adds the recovered by hop and by mosaic, and
`search`: what the dependents' searches did with their candidates and, in `recall`, the
recall of the true neighbours (same strip, true footprints overlapping by at least 20% of
the smaller, as in EPIC-054) among the candidates found and among those tried. With `--project`, a
recovered photo's product is chosen by the rule from the camera pose of its chosen
attempt, and its error measured: `graph_product` and `graph_product_rmse_m`; the summary
adds the orthophotos among the recovered and the median error of the usable photos as
the rule renders them (seeds by their own pose, recovered by their attempt's).
EPIC-056 Lote 4 (ADR-066 D5, D8): a dependent with two or more verified attempts gets
`graph_alternatives`, the error of each attempt on the ground truth (its homography and,
with the project, its product), and each split's `graph.alternatives` the true spread of
those errors per dependent, against which the divergence `reference-graph-sensitivity`
measures without ground truth is calibrated.
A benchmark for development, not a verdict.
"""

import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np

from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from dsgeorref_geo.contexts.reference_discovery.domain.provisional.evaluation import overlap

from ...domain.corpus.evaluation import _errors
from ...domain.corpus.gcp import GcpFile
from ...domain.corpus.records import Manifest
from ...domain.corpus.report import target_splits
from ...domain.corpus.truth import fit_homography, project
from .checking import load
from .graph_maintenance import load_graph, refreshed
from .ortho_evaluating import _camera

MIN_OVERLAP = 0.2  # share of the smaller true footprint, as in EPIC-054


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
        **_search_lanes(seeds, recovered),
        "usable_before": sum(r.get("verdict") == "accepted" for r in mine),
        "usable_after": status.count("seed") + status.count("dependent"),
        "seeds": status.count("seed"),
        "approved": sum(bool(r["graph"].get("approved")) for r in seeds),
        "recovered": status.count("dependent"),
        "unresolved": status.count("unresolved"),
        "unresolved_reasons": reasons,
        "alternatives": _alternatives_summary(mine),
        "median_rmse_m": {
            "seeds": _median([r.get("rmse_m") for r in seeds]),
            "recovered_through_graph": _median([r.get("graph_rmse_m") for r in recovered]),
            "recovered_direct": _median([r.get("rmse_m") for r in recovered]),
        },
    }


def _search_lanes(
    seeds: list[Mapping[str, Any]], recovered: list[Mapping[str, Any]]
) -> dict[str, Any]:
    """EPIC-055 Lote 5: the recovered by hop and by mosaic, the orthophotos among them, the
    median error of the usable photos as the rule would render them, and the recovered
    photos rendered worse than their own direct homography (decision of the Owner,
    15/12/2026: there must be none)."""
    by = [r["graph"].get("via_hop") for r in recovered]
    mosaic = sum(bool(r["graph"].get("mosaic")) for r in recovered)
    ortho = [(r.get("graph_product") or {}).get("product") for r in recovered]
    usable = [r.get("product_rmse_m", r.get("rmse_m")) for r in seeds]
    rendered = [r.get("graph_product_rmse_m", r.get("graph_rmse_m")) for r in recovered]
    usable += rendered
    worse = sum(
        e is not None and r.get("rmse_m") is not None and e > r["rmse_m"]
        for e, r in zip(rendered, recovered, strict=True)
    )
    return {
        "recovered_by": {"hop_1": by.count(1), "hop_2": by.count(2), "mosaic": mosaic},
        "recovered_worse_than_direct": worse,
        "orthophoto_recovered": ortho.count("orthophoto"),
        "median_rmse_m_usable_as_rendered": _median(usable),
    }


def _alternatives_summary(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Per dependent with alternatives, the spread of their true errors as rendered."""
    spread = {}
    for row in (r for r in rows if "graph_alternatives" in r):
        errors = [a.get("product_rmse_m", a.get("rmse_m")) for a in row["graph_alternatives"]]
        finite = [e for e in errors if e is not None and math.isfinite(e)]
        spread[row["pair_id"]] = round(max(finite) - min(finite), 1) if len(finite) > 1 else None
    return {"dependents": len(spread), "true_spread_m": dict(sorted(spread.items()))}


def _alternatives(
    row: dict[str, Any], attempts: Sequence[g.Edge], gcp: GcpFile | None, where: tuple[Path, Any]
) -> list[str]:
    """EPIC-056 Lote 4: each verified attempt of a dependent that has two or more, measured
    on the ground truth as a recovered photo is."""
    found: list[dict[str, Any]] = []
    problems: list[str] = []
    if gcp is None or len(attempts) < 2:
        return problems
    for edge in sorted(attempts, key=lambda e: e.edge_id):
        mine: dict[str, Any] = {"pair_id": row["pair_id"]}
        problems += _recovered(mine, gcp, (where[0] / "tentativas", edge.edge_id), where[1])
        entry = {"edge_id": edge.edge_id, "chosen": edge.chosen, "rmse_m": mine.get("graph_rmse_m")}
        if "graph_product" in mine:
            entry["product"] = mine["graph_product"]["product"]
            entry["product_rmse_m"] = mine["graph_product_rmse_m"]
        found.append(entry)
    row["graph_alternatives"] = found
    return problems


def _recovered(
    row: dict[str, Any], gcp: GcpFile, attempt: tuple[Path, str], chooser: ProductChooser | None
) -> list[str]:
    """The error of a recovered photo's own homography (its chosen attempt) and, with the
    project, of the product the rule chooses from the attempt's camera pose."""
    folder, name = attempt
    try:
        candidate = load(folder / f"{name}.json", "candidato da tentativa")
        points = [(x, y, e, n) for _, x, y, e, n in gcp.points]
        errors = _errors(candidate["homography"], points)
        row["graph_rmse_m"], row["graph_median_m"] = errors["rmse_m"], errors["median_m"]
        if chooser is None:
            return []
        product = chooser.choose(folder, name)
        found = chooser.pose(folder, name)
        camera = None if found is None or found[1] is None else _camera(chooser, found[1], gcp)
    except (OSError, ValueError, KeyError) as error:
        return [f"{row['pair_id']}: grafo: {error}"]
    row["graph_product"] = {"product": product.product, "reason": product.reason}
    row["graph_camera_rmse_m"] = None if camera is None else camera["rmse_m"]
    ortho = product.product == "orthophoto"
    row["graph_product_rmse_m"] = row["graph_camera_rmse_m"] if ortho else row["graph_rmse_m"]
    return []


def true_neighbours(
    nodes: Mapping[str, str], manifest: Manifest, gcps: Mapping[str, GcpFile]
) -> set[frozenset[str]]:
    """The true neighbours among the graph's photos (pair id -> target asset): same strip
    (leakage group), true footprints (corners through the ground truth's homography)
    overlapping by at least MIN_OVERLAP of the smaller."""
    pairs = {p.pair_id: p for p in manifest.pairs}
    strips = {a.asset_id: a.leakage_group for a in manifest.assets}
    quads = {}
    for node in sorted(nodes):
        gcp = gcps.get(pairs[node].gcp_set_id or "")
        if gcp is None:
            continue
        h = fit_homography([(x, y, e, n) for _, x, y, e, n in gcp.points])
        corners = np.array([[0, 0], [gcp.width, 0], [gcp.width, gcp.height], [0, gcp.height]])
        quads[node] = [(float(x), float(y)) for x, y in project(h, corners.astype(float))]
    return {
        frozenset((a, b))
        for a in quads
        for b in quads
        if a < b
        and strips.get(nodes[a]) == strips.get(nodes[b])
        and overlap(quads[a], quads[b]) >= MIN_OVERLAP
    }


def _splits(
    report: dict[str, Any],
    manifest: Manifest,
    searches: Mapping[str, Sequence[g.Candidate]],
    truth: set[frozenset[str]],
) -> None:
    pairs = {p.pair_id: p for p in manifest.pairs}
    split_of = target_splits(manifest)
    for name, split in report["splits"].items():
        mine = [
            r for r in report["pairs"] if split_of.get(pairs[r["pair_id"]].target_asset_id) == name
        ]
        split["summary"]["graph"] = graph_summary(mine)
        ids = {r["pair_id"] for r in mine}
        theirs = {d: cs for d, cs in searches.items() if d in ids}
        recall = g.retrieval_recall(theirs, {t for t in truth if t <= ids})
        split["summary"]["graph"]["search"] = {**g.summary(theirs), "recall": recall}


def _row(
    row: dict[str, Any],
    found: tuple[Mapping[str, Any], g.Edge | None, bool],
    gcp: GcpFile | None,
    where: tuple[Path, ProductChooser | None],
) -> list[str]:
    """One positive pair's graph fields: its resolution and, recovered, its errors."""
    resolution, edge, approved = found
    row["graph"] = {**resolution, "approved": approved}
    if edge is None:
        return []
    row["graph"] |= {"via_hop": edge.hop, "mosaic": list(edge.mosaic)}
    if resolution["status"] != "dependent" or gcp is None:
        return []
    return _recovered(row, gcp, (where[0] / "tentativas", edge.edge_id), where[1])


def add_graph(
    report: dict[str, Any],
    manifest: Manifest,
    gcps: Mapping[str, GcpFile],
    folders: tuple[Path, Path, Path],  # candidates, verdicts, graph
    chooser: ProductChooser | None = None,
) -> list[str]:
    graph, _, _ = load_graph(folders[2])
    edges, _ = refreshed(graph, (folders[0], folders[1]), audited=folders[2])
    resolution = g.resolve(graph.nodes, edges, graph.diagnostics, graph.searches)
    verified: dict[str, list[g.Edge]] = {}
    for edge in (e for e in edges if e.kind == "intra" and e.verified):
        verified.setdefault(edge.source, []).append(edge)
    chosen = {s: e for s, es in verified.items() for e in es if e.chosen}
    approved = {n.node_id for n in graph.nodes if n.approval is not None}
    pairs = {p.pair_id: p for p in manifest.pairs}
    problems = []
    for row in report["pairs"]:
        pair_id = row["pair_id"]
        pair = pairs[pair_id]
        if pair.kind != "positive" or pair_id not in resolution:
            continue
        found = (resolution[pair_id], chosen.get(pair_id), pair_id in approved)
        gcp = gcps.get(pair.gcp_set_id or "")
        problems += _row(row, found, gcp, (folders[2], chooser))
        problems += _alternatives(row, verified.get(pair_id, []), gcp, (folders[2], chooser))
    nodes = {n.node_id: n.target_asset_id for n in graph.nodes}
    _splits(report, manifest, graph.searches, true_neighbours(nodes, manifest, gcps))
    return problems
