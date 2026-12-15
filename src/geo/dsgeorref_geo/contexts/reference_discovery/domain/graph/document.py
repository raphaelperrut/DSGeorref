"""The `reference-graph` 1.3.0 document (EPIC-053, ADR-063; EPIC-055, ADR-065; EPIC-056,
ADR-066): made by `graph_document` from the nodes, the edges and the dependents' searches,
read back by `parse_graph` (1.2.0, 1.1.0 and 1.0.0 graphs too), which fails closed when the
graph does not hold together (checking.py) or when its components and resolution are not
what the edges give. 1.3.0 adds the lineage of the camera poses and of the reference
raster: `pose_sha256` on every node, `pose_sha256` and `reference_sha256` on every intra
edge's evidence (null where there is none)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .checking import check_graph as _check
from .components import Component, components, resolve
from .errors import GraphError
from .model import (
    KINDS,
    STATES,
    VERDICTS,
    Approval,
    Candidate,
    Edge,
    Evidence,
    GraphProfile,
    Node,
)

GRAPH_VERSION = "1.3.0"  # poses and reference in the lineage (EPIC-056, ADR-066)
READ = ("1.3.0", "1.2.0", "1.1.0")  # same top fields; 1.0.0: no search, one hop
PROJECTED = ("1.3.0", "1.2.0")  # the versions that may record run.project
PROJECT = {"sha256", "camera_profile_sha256", "ortho_profile", "mirror_sha256"}
KEYS_1_0 = {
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
KEYS = KEYS_1_0 | {"search"}


@dataclass(frozen=True)
class ReferenceGraph:
    graph_id: str
    profile: GraphProfile
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    diagnostics: dict[str, str]
    components: tuple[Component, ...]
    resolution: dict[str, dict[str, str | None]]
    searches: dict[str, tuple[Candidate, ...]] = field(default_factory=dict)
    run: dict[str, Any] = field(default_factory=dict)

    @property
    def project(self) -> dict[str, str] | None:
        """The georeferencing project the references were rendered with (EPIC-055 Lote 4,
        ADR-062: the product its rule chose), when there was one."""
        found = self.run.get("project")
        return None if found is None else dict(found)


def _approval(raw: Any) -> Approval | None:
    if raw is None:
        return None
    return Approval(str(raw["by"]), str(raw["reason"]), str(raw["at"]), str(raw["verdict_sha256"]))


def _lineage(raw: Mapping[str, Any], keys: tuple[str, ...], strict: bool) -> list[Any]:
    """The lineage fields of 1.3.0 (required there; absent before, read as null)."""
    if strict and not set(keys) <= set(raw):
        raise GraphError(f"grafo 1.3.0: faltam {', '.join(k for k in keys if k not in raw)}")
    return [raw.get(k) for k in keys]


def _node(raw: Mapping[str, Any], strict: bool = False) -> Node:
    verdict = raw["verdict"]
    if verdict is not None and verdict not in VERDICTS:
        raise GraphError(f"nó {raw['node_id']}: veredito desconhecido {verdict!r}")
    (pose,) = _lineage(raw, ("pose_sha256",), strict)
    return Node(
        str(raw["node_id"]),
        str(raw["target_asset_id"]),
        raw["candidate_sha256"],
        raw["verdict_sha256"],
        verdict,
        _approval(raw.get("approval")),
        pose,
    )


def _evidence(raw: Any, strict: bool = False) -> Evidence | None:
    if raw is None:
        return None
    pose, reference = _lineage(raw, ("pose_sha256", "reference_sha256"), strict)
    return Evidence(
        str(raw["candidate_sha256"]),
        str(raw["verdict_sha256"]),
        str(raw["verdict"]),
        raw["transfer_error_p50_m"],
        raw["coverage_cells"],
        raw["inlier_ratio"],
        pose,
        reference,
    )


def _edge(raw: Mapping[str, Any], strict: bool = False) -> Edge:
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
        _evidence(raw.get("evidence"), strict),
        bool(raw.get("chosen", False)),
        int(raw.get("hop", 1)),
        tuple(str(n) for n in raw.get("mosaic", ())),
    )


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


def _profile_document(profile: GraphProfile) -> dict[str, Any]:
    return {
        "max_depth": profile.max_depth,
        "choice": profile.choice,
        "attempts_per_photo": profile.attempts_per_photo,
        "attempts_total": profile.attempts_total,
        "mosaic": profile.mosaic,
    }


def _search_document(searches: Mapping[str, Sequence[Candidate]]) -> dict[str, Any]:
    return {
        dependent: [{**c.__dict__, "sources": list(c.sources)} for c in candidates]
        for dependent, candidates in sorted(searches.items())
    }


def graph_document(
    head: Mapping[str, Any],
    profile: GraphProfile,
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    diagnostics: Mapping[str, str],
    searches: Mapping[str, Sequence[Candidate]] | None = None,
) -> dict[str, Any]:
    """`head`: graph_id, created_at, run and previous (the graph a retry starts from);
    `searches`: the candidates of each dependent (ADR-065), when a search was made."""
    found = dict(searches or {})
    _check({n.node_id: n for n in nodes}, edges, profile, found)
    return {
        "schema_version": GRAPH_VERSION,
        **{k: head[k] for k in ("graph_id", "created_at", "run", "previous")},
        "profile": _profile_document(profile),
        "nodes": [_node_document(n) for n in nodes],
        "edges": [_edge_document(e) for e in edges],
        "diagnostics": dict(sorted(diagnostics.items())),
        "search": _search_document(found),
        "components": _components(components(nodes, edges)),
        "resolution": resolve(nodes, edges, diagnostics, found),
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
        "pose_sha256": node.pose_sha256,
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
        "hop": edge.hop,
        "mosaic": list(edge.mosaic),
    }


def _read(
    document: Mapping[str, Any],
) -> tuple[GraphProfile, tuple[Node, ...], tuple[Edge, ...], dict[str, tuple[Candidate, ...]]]:
    strict = document["schema_version"] == GRAPH_VERSION
    raw = document["profile"]
    profile = GraphProfile(
        int(raw["max_depth"]),
        str(raw["choice"]),
        int(raw.get("attempts_per_photo", 3)),
        raw.get("attempts_total"),
        bool(raw.get("mosaic", False)),
    )
    nodes = tuple(_node(n, strict) for n in document["nodes"])
    edges = tuple(_edge(e, strict) for e in document["edges"])
    searches = {
        str(d): tuple(
            Candidate(
                str(c["node"]),
                tuple(c["sources"]),
                c["score"],
                c["overlap"],
                str(c["state"]),
                c["reason"],
            )
            for c in cs
        )
        for d, cs in document.get("search", {}).items()
    }
    return profile, nodes, edges, searches


def parse_graph(document: Mapping[str, Any]) -> ReferenceGraph:
    """A 1.3.0, 1.2.0 or 1.1.0 graph, or a 1.0.0 one (EPIC-053: no search, one hop, the
    default budget)."""
    version = document.get("schema_version")
    expected = KEYS if version in READ else KEYS_1_0 if version == "1.0.0" else None
    if expected is None or set(document) != expected:
        raise GraphError("grafo: campos ou versão inesperados")
    _check_run(document["run"], version)
    try:
        profile, nodes, edges, searches = _read(document)
    except (KeyError, TypeError, ValueError) as error:
        if isinstance(error, GraphError):
            raise
        raise GraphError(f"grafo malformado: {error}") from error
    by_id = {n.node_id: n for n in nodes}
    if len(by_id) != len(nodes):
        raise GraphError("grafo: nó repetido")
    _check(by_id, edges, profile, searches)
    diagnostics = dict(document["diagnostics"])
    found = components(nodes, edges)
    resolution = resolve(nodes, edges, diagnostics, searches)
    if document["components"] != _components(found) or document["resolution"] != resolution:
        raise GraphError("grafo: componentes ou resolução não conferem com as arestas")
    return ReferenceGraph(
        str(document["graph_id"]), profile, nodes, edges, diagnostics, tuple(found), resolution,
        searches, dict(document["run"]),
    )  # fmt: skip


def _check_run(run: Any, version: Any) -> None:
    """`run.project` only from 1.2.0, and whole when present."""
    if not isinstance(run, Mapping):
        raise GraphError("grafo: run malformado")
    project = run.get("project")
    if project is None:
        return
    if version not in PROJECTED or not isinstance(project, Mapping) or set(project) != PROJECT:
        raise GraphError("grafo: run.project malformado")
