"""The sensitivity of a reference graph (EPIC-056 Lote 3, ADR-066 D5 and D6, REQ-RMV-003).

What the graph's results rest on, measured by removal, never assumed:
- an **articulation** is a photo whose removal leaves other photos without a result (a seed
  with dependents, a photo recovered at hop 1 that supports hop 2, a photo of a mosaic);
  its leverage is how many lose their result;
- a **bridge** is a dependent's chosen edge: removed, the dependent falls back on another
  verified attempt if it has one, else it loses its result and so does what leaned on it.
  One with no other verified attempt is the dependent's `single_support`;
- **alternatives**: a dependent with two or more verified attempts has their divergence
  measured (by the caller, without ground truth, in metres); above the profile's limit the
  attempts contradict each other, so none can be trusted: the dependent is split off
  (D6), its edges invalidated (`inconsistent_alternatives`) and what leaned on it too.
A single support keeps its result: the report says it rests on one edge.
"""

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .components import choose, components, resolve
from .errors import GraphError
from .invalidation import invalidate
from .model import Candidate, Edge, Node

INCONSISTENT = "inconsistent_alternatives"
KINDS_FOUND = ("articulations", "bridges", "alternatives")


@dataclass(frozen=True)
class SensitivityProfile:
    """`graph-sensitivity-profile` 1.0.0: the divergence above which a dependent's verified
    attempts contradict each other (metres) and the grid of photo points it is measured on
    (points per side)."""

    profile_id: str
    profile_version: str
    provisional: bool
    max_divergence_m: float
    grid: int = 5

    def __post_init__(self) -> None:
        if self.max_divergence_m <= 0 or not 2 <= self.grid <= 20:
            raise GraphError("perfil de sensibilidade: limite ou grade inválidos")


@dataclass(frozen=True)
class Graphish:
    """What a removal is computed on: the graph's nodes, edges (refreshed), diagnostics and
    searches."""

    nodes: Sequence[Node]
    edges: Sequence[Edge]
    diagnostics: Mapping[str, str]
    searches: Mapping[str, Sequence[Candidate]]

    def resolved(self, edges: Sequence[Edge] | None = None) -> set[str]:
        found = resolve(
            self.nodes, self.edges if edges is None else edges, self.diagnostics, self.searches
        )
        return {k for k, v in found.items() if v["status"] in ("seed", "dependent")}


def _survivors(graph: Graphish, gone: Collection[str], cut: Edge | None = None) -> set[str]:
    """The photos still resolved once the photos `gone` (and the edge `cut`) can no longer be
    leaned on: each dependent chooses again among the verified attempts it has left, as a
    retry would; whoever is lost so is no longer leaned on either, until nothing changes."""
    lost = set(gone)
    while True:
        kept = [
            e
            for e in graph.edges
            if e != cut and e.source not in gone and not set(e.leans_on) & lost
        ]
        best = {}
        for source in {e.source for e in kept if e.kind == "intra"}:
            best[source] = choose(e for e in kept if e.source == source)
        kept = [replace(e, chosen=e == best[e.source]) if e.kind == "intra" else e for e in kept]
        alive = graph.resolved(kept)
        now = lost | (graph.resolved() - alive)
        if now == lost:
            return alive
        lost = now


def without_photo(graph: Graphish, node: str) -> set[str]:
    """The photos that lose their result if `node` can no longer be leaned on (itself
    aside)."""
    return graph.resolved() - _survivors(graph, {node}) - {node}


def without_edge(graph: Graphish, edge: Edge) -> set[str]:
    """The photos that lose their result if `edge` is removed: its dependent chooses again
    among its other verified attempts; with none left, it and what leaned on it lose."""
    return graph.resolved() - _survivors(graph, set(), edge)


def _verified(edges: Sequence[Edge]) -> dict[str, list[Edge]]:
    found: dict[str, list[Edge]] = {}
    for edge in edges:
        if edge.kind == "intra" and edge.verified:
            found.setdefault(edge.source, []).append(edge)
    return found


def _removals(
    graph: Graphish, verified: Mapping[str, list[Edge]]
) -> Iterator[tuple[str, str, Any]]:
    """(photo, kind, entry) for every articulation and bridge: what loses results when
    removed."""
    for node in sorted(graph.resolved()):
        if losers := without_photo(graph, node):
            yield node, "articulations", {"node": node, "leverage": len(losers),
                                          "losers": sorted(losers)}  # fmt: skip
    for edge in (e for e in graph.edges if e.kind == "intra" and e.chosen and e.verified):
        if losers := without_edge(graph, edge):
            entry = {"edge_id": edge.edge_id, "dependent": edge.source, "leverage": len(losers)}
            single = len(verified[edge.source]) == 1
            yield edge.source, "bridges", {**entry, "losers": sorted(losers),
                                           "single_support": single}  # fmt: skip


def analyse(
    graph: Graphish, divergence: Mapping[str, float | None], profile: SensitivityProfile
) -> dict[str, Any]:
    """Articulations, bridges and alternatives per component, and the dependents whose
    alternatives diverge beyond the profile (`inconsistent`)."""
    verified = _verified(graph.edges)
    where = {n: c.component_id for c in components(graph.nodes, graph.edges) for n in c.nodes}
    found: dict[str, dict[str, list[dict[str, Any]]]] = {}
    entries = list(_removals(graph, verified))
    inconsistent = []
    for dependent, attempts in sorted(verified.items()):
        if len(attempts) < 2:
            continue
        spread = divergence.get(dependent)
        entries.append((dependent, "alternatives", {"dependent": dependent,
                        "attempts": len(attempts), "divergence_m": spread}))  # fmt: skip
        if spread is not None and spread > profile.max_divergence_m:
            inconsistent.append(dependent)
    for node, kind, entry in entries:
        lists = found.setdefault(where[node], {k: [] for k in KINDS_FOUND})
        lists[kind].append(entry)
    return {"components": found, "inconsistent": inconsistent}


def split(
    graph: Graphish, inconsistent: Collection[str]
) -> tuple[tuple[Edge, ...], dict[str, str]]:
    """D6: the dependents whose alternatives contradict each other lose their edges
    (`inconsistent_alternatives`) and what leaned on them too; their reason says why."""
    edges = invalidate(graph.edges, dict.fromkeys(inconsistent, INCONSISTENT))
    return edges, {**graph.diagnostics, **dict.fromkeys(inconsistent, INCONSISTENT)}
