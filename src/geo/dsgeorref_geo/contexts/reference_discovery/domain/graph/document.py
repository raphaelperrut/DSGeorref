"""The `reference-graph` 1.0.0 document (EPIC-053, ADR-063): made by `graph_document` from the
nodes and edges, read back by `parse_graph`, which fails closed when the graph does not hold
together: an edge to nowhere, a seed that may not seed, an intra edge without evidence or not
accepted by the dependent's own SGV, a dependent leaning on something that is not a seed (one
hop only), two chosen edges for one photo, or components and resolution that are not what
the edges give."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .components import Component, components, resolve
from .errors import GraphError
from .model import (
    EXTERNAL,
    KINDS,
    SEED_ORIGINS,
    STATES,
    VERDICTS,
    Approval,
    Edge,
    Evidence,
    GraphProfile,
    Node,
)

GRAPH_VERSION = "1.0.0"
KEYS = {
    "schema_version",
    "graph_id",
    "created_at",
    "run",
    "previous",
    "profile",
    "nodes",
    "edges",
    "diagnostics",
    "components",
    "resolution",
}


@dataclass(frozen=True)
class ReferenceGraph:
    graph_id: str
    profile: GraphProfile
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    diagnostics: dict[str, str]
    components: tuple[Component, ...]
    resolution: dict[str, dict[str, str | None]]


def _approval(raw: Any) -> Approval | None:
    if raw is None:
        return None
    return Approval(str(raw["by"]), str(raw["reason"]), str(raw["at"]), str(raw["verdict_sha256"]))


def _node(raw: Mapping[str, Any]) -> Node:
    verdict = raw["verdict"]
    if verdict is not None and verdict not in VERDICTS:
        raise GraphError(f"nó {raw['node_id']}: veredito desconhecido {verdict!r}")
    return Node(
        str(raw["node_id"]),
        str(raw["target_asset_id"]),
        raw["candidate_sha256"],
        raw["verdict_sha256"],
        verdict,
        _approval(raw.get("approval")),
    )


def _evidence(raw: Any) -> Evidence | None:
    if raw is None:
        return None
    return Evidence(
        str(raw["candidate_sha256"]),
        str(raw["verdict_sha256"]),
        str(raw["verdict"]),
        raw["transfer_error_p50_m"],
        raw["coverage_cells"],
        raw["inlier_ratio"],
    )


def _edge(raw: Mapping[str, Any]) -> Edge:
    if "provisional" in (raw["kind"], raw.get("origin"), raw.get("reason")):
        raise GraphError(f"aresta {raw['edge_id']}: componente provisório nunca é aresta")
    if raw["kind"] not in KINDS or raw["state"] not in STATES:
        raise GraphError(f"aresta {raw['edge_id']}: tipo ou estado desconhecido")
    return Edge(
        str(raw["edge_id"]),
        str(raw["kind"]),
        str(raw["source"]),
        str(raw["target"]),
        str(raw["state"]),
        str(raw["reason"]),
        raw.get("origin"),
        _evidence(raw.get("evidence")),
        bool(raw.get("chosen", False)),
    )


def _seed_problem(edge: Edge, node: Node) -> str | None:
    if not edge.target.startswith(EXTERNAL):
        return "seed aponta para outra foto"
    if edge.origin not in SEED_ORIGINS or edge.chosen or edge.evidence is not None:
        return "seed malformada"
    if edge.verified and not node.may_seed():
        return "seed de foto que não pode ser referência (só aceita ou aprovada)"
    if edge.verified and (edge.origin == "owner_approved") != (node.approval is not None):
        return "origem da seed não confere com a aprovação"
    return None


def _intra_problem(edge: Edge, nodes: Mapping[str, Node], seeds: set[str]) -> str | None:
    if edge.target not in nodes or edge.target == edge.source:
        return "aresta intra para foto desconhecida"
    if edge.evidence is None or edge.origin is not None:
        return "aresta intra sem evidência direta"
    if edge.verified and edge.evidence.verdict != "accepted":
        return "aresta verificada sem aceite do SGV da dependente"
    if edge.verified and edge.target not in seeds:
        return "dependente apoiada em foto que não é seed (um salto só)"
    if edge.chosen and edge.state == "refused":  # invalidated keeps the choice it had
        return "aresta escolhida sem estar verificada"
    return None


def _no_provisional(edges: Sequence[Edge]) -> None:
    """REQ-DIS-001: a provisional component (EPIC-054) is never an edge of the graph."""
    if any(e.kind not in KINDS or "provisional" in (e.origin, e.reason) for e in edges):
        raise GraphError("componente provisório nunca é aresta do grafo (REQ-DIS-001)")


def _check(nodes: Mapping[str, Node], edges: Sequence[Edge]) -> None:
    _no_provisional(edges)
    seeds = {e.source for e in edges if e.kind == "seed" and e.verified}
    ids: set[str] = set()
    chosen: set[str] = set()
    for edge in edges:
        if edge.edge_id in ids or edge.source not in nodes:
            raise GraphError(f"aresta {edge.edge_id}: repetida ou de foto desconhecida")
        ids.add(edge.edge_id)
        if edge.kind == "seed":
            problem = _seed_problem(edge, nodes[edge.source])
        else:
            problem = _intra_problem(edge, nodes, seeds)
        if problem is None and edge.chosen and (edge.source in chosen or edge.source in seeds):
            problem = "mais de uma escolha para a mesma foto"
        if problem is not None:
            raise GraphError(f"aresta {edge.edge_id}: {problem}")
        if edge.chosen:
            chosen.add(edge.source)


def _components(found: Sequence[Component]) -> list[dict[str, Any]]:
    return [
        {
            "component_id": c.component_id,
            "nodes": list(c.nodes),
            "seeds": list(c.seeds),
            "status": c.status,
        }
        for c in found
    ]


def graph_document(
    head: Mapping[str, Any],
    profile: GraphProfile,
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    diagnostics: Mapping[str, str],
) -> dict[str, Any]:
    """`head`: graph_id, created_at, run and previous (the graph a retry starts from)."""
    _check({n.node_id: n for n in nodes}, edges)
    return {
        "schema_version": GRAPH_VERSION,
        **{k: head[k] for k in ("graph_id", "created_at", "run", "previous")},
        "profile": {"max_depth": profile.max_depth, "choice": profile.choice},
        "nodes": [_node_document(n) for n in nodes],
        "edges": [_edge_document(e) for e in edges],
        "diagnostics": dict(sorted(diagnostics.items())),
        "components": _components(components(nodes, edges)),
        "resolution": resolve(nodes, edges, diagnostics),
    }


def _node_document(node: Node) -> dict[str, Any]:
    approval = node.approval
    return {
        "node_id": node.node_id,
        "target_asset_id": node.target_asset_id,
        "candidate_sha256": node.candidate_sha256,
        "verdict_sha256": node.verdict_sha256,
        "verdict": node.verdict,
        "approval": None if approval is None else dict(approval.__dict__),
    }


def _edge_document(edge: Edge) -> dict[str, Any]:
    evidence = edge.evidence
    return {
        "edge_id": edge.edge_id,
        "kind": edge.kind,
        "source": edge.source,
        "target": edge.target,
        "state": edge.state,
        "reason": edge.reason,
        "origin": edge.origin,
        "evidence": None if evidence is None else dict(evidence.__dict__),
        "chosen": edge.chosen,
    }


def parse_graph(document: Mapping[str, Any]) -> ReferenceGraph:
    if set(document) != KEYS or document["schema_version"] != GRAPH_VERSION:
        raise GraphError("grafo: campos ou versão inesperados")
    try:
        raw = document["profile"]
        profile = GraphProfile(int(raw["max_depth"]), str(raw["choice"]))
        nodes = tuple(_node(n) for n in document["nodes"])
        edges = tuple(_edge(e) for e in document["edges"])
    except (KeyError, TypeError) as error:
        raise GraphError(f"grafo malformado: {error}") from error
    by_id = {n.node_id: n for n in nodes}
    if len(by_id) != len(nodes):
        raise GraphError("grafo: nó repetido")
    _check(by_id, edges)
    diagnostics = dict(document["diagnostics"])
    found = components(nodes, edges)
    resolution = resolve(nodes, edges, diagnostics)
    if document["components"] != _components(found) or document["resolution"] != resolution:
        raise GraphError("grafo: componentes ou resolução não conferem com as arestas")
    return ReferenceGraph(
        str(document["graph_id"]), profile, nodes, edges, diagnostics, tuple(found), resolution
    )
