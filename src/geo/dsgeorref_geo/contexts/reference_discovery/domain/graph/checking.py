"""Whether a reference graph holds together (ADR-063, ADR-065), checked when it is made and
when it is read: no edge to nowhere, no seed that may not seed, no intra edge without
direct evidence or without its dependent's own SGV acceptance, one hop on seeds and a second
hop only on photos recovered at the first (with max_depth 2; a mosaic there may join
seeds), mosaics only when the profile allows them and only as the last resort, no
provisional component as an edge (REQ-DIS-001), one choice per photo, and a search that
agrees with the edges and the budget (REQ-DIS-002)."""

from collections.abc import Mapping, Sequence

from .errors import GraphError
from .model import EXTERNAL, KINDS, SEED_ORIGINS, Candidate, Edge, GraphProfile, Node
from .search import check_searches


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


def _intra_problem(
    edge: Edge, nodes: Mapping[str, Node], seeds: set[str], first: set[str]
) -> str | None:
    if not set(edge.leans_on) <= set(nodes) or edge.source in edge.leans_on:
        return "aresta intra para foto desconhecida"
    if edge.evidence is None or edge.origin is not None:
        return "aresta intra sem evidência direta"
    if edge.verified and edge.evidence.verdict != "accepted":
        return "aresta verificada sem aceite do SGV da dependente"
    if edge.verified and (hop := _hop_problem(edge, seeds, first)):
        return hop
    if edge.chosen and edge.state == "refused":  # invalidated keeps the choice it had
        return "aresta escolhida sem estar verificada"
    return None


def _hop_problem(edge: Edge, seeds: set[str], first: set[str]) -> str | None:
    """One hop leans on seeds only; two hops, on photos recovered at hop 1 (a mosaic at hop
    2, the last resort, may join seeds to them, EPIC-055 Lote 4)."""
    leaned = set(edge.leans_on)
    if edge.hop == 1 and not leaned <= seeds:
        return "dependente apoiada em foto que não é seed (um salto só)"
    allowed = first | seeds if edge.mosaic else first
    if edge.hop == 2 and not (leaned <= allowed and leaned & first):
        return "salto 2 apoiado em foto que não foi recuperada no salto 1"
    return None


def _no_provisional(edges: Sequence[Edge]) -> None:
    """REQ-DIS-001: a provisional component (EPIC-054) is never an edge of the graph."""
    if any(e.kind not in KINDS or "provisional" in (e.origin, e.reason) for e in edges):
        raise GraphError("componente provisório nunca é aresta do grafo (REQ-DIS-001)")


def _hops(edges: Sequence[Edge], profile: GraphProfile) -> set[str]:
    """The photos recovered at hop 1 (a hop-2 edge may lean on them), after checking every
    intra edge's hop and mosaic against the profile."""
    for edge in edges:
        if edge.kind == "seed" and (edge.hop != 1 or edge.mosaic):
            raise GraphError(f"aresta {edge.edge_id}: seed sem salto nem mosaico")
        if edge.kind == "intra" and not 1 <= edge.hop <= profile.max_depth:
            raise GraphError(f"aresta {edge.edge_id}: salto {edge.hop} além do max_depth")
        if edge.mosaic and not profile.mosaic:
            raise GraphError(f"aresta {edge.edge_id}: mosaico sem o perfil permitir")
    return {e.source for e in edges if e.kind == "intra" and e.hop == 1 and e.chosen and e.verified}


def _search_known(nodes: Mapping[str, Node], searches: Mapping[str, Sequence[Candidate]]) -> None:
    named = {*searches, *(c.node for cs in searches.values() for c in cs)}
    if not named <= set(nodes):
        raise GraphError("busca: dependente ou candidata desconhecida")


def check_graph(
    nodes: Mapping[str, Node],
    edges: Sequence[Edge],
    profile: GraphProfile,
    searches: Mapping[str, Sequence[Candidate]],
) -> None:
    """The graph holds together (fail-closed): see the module's docstring."""
    _no_provisional(edges)
    first = _hops(edges, profile)
    _search_known(nodes, searches)
    check_searches(searches, edges, profile)
    _edges(nodes, edges, first)


def _edges(nodes: Mapping[str, Node], edges: Sequence[Edge], first: set[str]) -> None:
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
            problem = _intra_problem(edge, nodes, seeds, first)
        if problem is None and edge.chosen and (edge.source in chosen or edge.source in seeds):
            problem = "mais de uma escolha para a mesma foto"
        if problem is not None:
            raise GraphError(f"aresta {edge.edge_id}: {problem}")
        if edge.chosen:
            chosen.add(edge.source)
