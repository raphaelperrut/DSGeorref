"""Keeping a reference graph honest (EPIC-053 Lote 3, ADR-063, ADR-048).

- `load_graph(folder)`: the graph `ops reference-graph` wrote, read fail-closed, with the
  SHA-256 of its file (a new graph names it as `previous`).
- `current(graph, folders)`: the candidate, verdict and camera pose each photo has now.
- `refreshed(graph, folders, audited)`: the edges again, invalidated where a photo's
  candidate, verdict or pose is no longer the one the graph recorded, or (with the graph's
  folder) where its direct evidence on disk does not hold (graph_audit.py, EPIC-056), and
  down to what depended on it.
- `approve(nodes, wanted, by, reason)`: a person's approval of reviewable photos as
  references. Only a reviewable photo can be approved; the verdict stays as it is and the
  approval names it by SHA-256, so a new verdict drops the approval.
- `check_file`: `ops reference-graph-check GRAPH_DIR --candidates DIR --verdicts DIR [--out
  DIR]`: what changed since the graph (candidates, verdicts, poses, and the audit of the
  direct evidence), what that invalidates, and what each photo resolves to now; with
  --out, the graph again (a new one, `previous` pointing at the old). Exit 0 nothing
  changed, 3 something was invalidated, 1 unusable.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import sgv
from .bootstrap_attempt import pose_digest
from .checking import load
from .graph_audit import audit

GRAPH = "reference-graph.json"
OK, CHANGED, UNUSABLE = 0, 3, 1


def load_graph(folder: Path) -> tuple[g.ReferenceGraph, dict[str, Any], str]:
    path = folder / GRAPH
    document = load(path, "grafo de referências")
    if not isinstance(document, dict):
        raise g.GraphError("grafo ilegível")
    return g.parse_graph(document), document, hashlib.sha256(path.read_bytes()).hexdigest()


def _digest(path: Path, what: str) -> str | None:
    return sgv.digest(load(path, what)) if path.is_file() else None


def current(
    graph: g.ReferenceGraph, folders: tuple[Path, Path]
) -> dict[str, tuple[str | None, str | None, str | None]]:
    """The candidate, verdict and camera pose (`<pair>.camera.json` next to the candidate,
    EPIC-056) each photo has now, by digest."""
    return {
        n.node_id: (
            _digest(folders[0] / f"{n.node_id}.json", "candidato"),
            _digest(folders[1] / f"{n.node_id}.json", "veredito"),
            pose_digest((folders[0], n.node_id)),
        )
        for n in graph.nodes
    }


def refreshed(
    graph: g.ReferenceGraph, folders: tuple[Path, Path], audited: Path | None = None
) -> tuple[tuple[g.Edge, ...], dict[str, str]]:
    """The edges again, invalidated where an input changed; with `audited` (the graph's
    folder), also where the direct evidence on disk does not hold (EPIC-056, ADR-066 D3)."""
    reasons = g.changed(graph.nodes, current(graph, folders))
    if audited is not None:
        found = audit(graph, audited, folders[0])
        reasons |= {k: v for k, v in found.items() if k not in reasons}
    return g.invalidate(graph.edges, reasons), reasons


def approve(
    nodes: Sequence[g.Node], wanted: Iterable[str], by: str | None, reason: str | None
) -> list[g.Node]:
    wanted = list(wanted)
    if wanted and (not by or not reason):
        raise g.GraphError("--approve exige --by e --reason")
    known = {n.node_id for n in nodes}
    if unknown := sorted(set(wanted) - known):
        raise g.GraphError(f"foto fora do grafo: {', '.join(unknown)}")
    at = datetime.now(UTC).isoformat(timespec="seconds")
    found = []
    for node in nodes:
        if node.node_id in wanted:
            if node.verdict != "reviewable" or node.verdict_sha256 is None:
                raise g.GraphError(f"{node.node_id}: só foto revisável pode ser aprovada")
            approval = g.Approval(str(by), str(reason), at, node.verdict_sha256)
            node = replace(node, approval=approval)
        found.append(node)
    return found


def carried(nodes: Sequence[g.Node], previous: g.ReferenceGraph | None) -> list[g.Node]:
    """The approvals of the previous graph, for photos whose verdict did not change."""
    if previous is None:
        return list(nodes)
    before = {n.node_id: n.approval for n in previous.nodes if n.approval is not None}
    return [
        replace(n, approval=before[n.node_id])
        if n.node_id in before and before[n.node_id].verdict_sha256 == n.verdict_sha256
        else n
        for n in nodes
    ]


def _document(
    graph: g.ReferenceGraph,
    document: Mapping[str, Any],
    sha: str,
    edges: Sequence[g.Edge],
) -> dict[str, Any]:
    head = {
        "graph_id": f"{document['graph_id'].split('~')[0]}~{datetime.now(UTC):%Y%m%dT%H%M%SZ}",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": document["run"],
        "previous": {"graph_id": graph.graph_id, "sha256": sha},
    }
    return g.graph_document(
        head, graph.profile, graph.nodes, edges, graph.diagnostics, graph.searches
    )


def check_file(
    folder: Path, folders: tuple[Path, Path], out: Path | None = None
) -> tuple[dict[str, Any], int]:
    try:
        graph, document, sha = load_graph(folder)
        edges, reasons = refreshed(graph, folders, audited=folder)
    except (ValueError, OSError, KeyError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    invalidated = [e.edge_id for e in edges if e.state == "invalidated"]
    report: dict[str, Any] = {
        "ok": not reasons,
        "graph_id": graph.graph_id,
        "changed": reasons,
        "invalidated": invalidated,
        "resolution": g.resolve(graph.nodes, edges, graph.diagnostics, graph.searches),
        "graph": None,
    }
    if out is not None and reasons:
        try:
            out.mkdir(parents=True, exist_ok=True)
            fresh = _document(graph, document, sha, edges)
            (out / GRAPH).write_text(json.dumps(fresh, indent=1) + "\n", encoding="utf-8")
        except OSError as error:
            return {"ok": False, "problems": [f"pasta de saída inutilizável: {error}"]}, UNUSABLE
        report["graph"] = str(out / GRAPH)
    return report, OK if not reasons else CHANGED
