"""Components, the dependents' choice and what each photo resolves to (ADR-063, REQ-REF-001).

A component is a set of photos joined by verified edges (the external reference does not
join photos: two seeds are two components unless an intra edge joins them). With a seed it
is anchored; without, unanchored, and never georeferenced. A photo with no verified edge at
all is isolated. A photo resolves to:
- `seed`: its own homography, accepted by its SGV (or a reviewable one a person approved);
- `dependent`: its own homography too, found against a seed's rendering and accepted by its
  own SGV (the chosen intra edge);
- `unresolved`: nothing, with the reason. Never a forced edge.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .model import Edge, Node


@dataclass(frozen=True)
class Component:
    component_id: str
    nodes: tuple[str, ...]
    seeds: tuple[str, ...]

    @property
    def status(self) -> str:
        if self.seeds:
            return "anchored"
        return "isolated" if len(self.nodes) == 1 else "unanchored"


def choose(edges: Iterable[Edge]) -> Edge | None:
    """Among a dependent's verified intra edges (one per neighbour tried against it), the
    one whose result for the dependent is best by its own SGV: the least transfer error on
    the external reference, then the most coverage, then the neighbour's id. The
    neighbour's own quality plays no part: a neighbour slightly worse in its SGV may overlap
    more and give the dependent the better result."""
    ranked = [
        (_low(e.evidence.transfer_error_p50_m), -_high(e.evidence.coverage_cells), e.target, e)
        for e in edges
        if e.kind == "intra" and e.verified and e.evidence is not None
    ]
    return min(ranked, key=lambda r: r[:3])[3] if ranked else None


def _low(value: float | None) -> float:
    return float("inf") if value is None else value


def _high(value: float | None) -> float:
    return float("-inf") if value is None else value


def _find(parent: dict[str, str], node: str) -> str:
    while parent[node] != node:
        parent[node] = parent[parent[node]]
        node = parent[node]
    return node


def components(nodes: Sequence[Node], edges: Sequence[Edge]) -> list[Component]:
    parent = {n.node_id: n.node_id for n in nodes}
    for edge in edges:
        if edge.kind == "intra" and edge.verified:
            a, b = _find(parent, edge.source), _find(parent, edge.target)
            parent[max(a, b)] = min(a, b)
    seeds = {e.source for e in edges if e.kind == "seed" and e.verified}
    groups: dict[str, list[str]] = {}
    for node in nodes:
        groups.setdefault(_find(parent, node.node_id), []).append(node.node_id)
    found = []
    for index, members in enumerate(sorted(sorted(g) for g in groups.values())):
        found.append(
            Component(
                f"c{index + 1:03d}",
                tuple(members),
                tuple(m for m in members if m in seeds),
            )
        )
    return found


def resolve(
    nodes: Sequence[Node], edges: Sequence[Edge], diagnostics: Mapping[str, str] | None = None
) -> dict[str, dict[str, str | None]]:
    """What each photo resolves to: {status, via, reason}; `diagnostics`: why a photo had
    nothing to try (no candidate, no overlapping seed), from whoever built the graph."""
    told = diagnostics or {}
    seeds = {e.source for e in edges if e.kind == "seed" and e.verified}
    by_source: dict[str, list[Edge]] = {}
    for edge in edges:
        by_source.setdefault(edge.source, []).append(edge)
    found: dict[str, dict[str, str | None]] = {}
    for node in nodes:
        mine = by_source.get(node.node_id, [])
        if node.node_id in seeds:
            found[node.node_id] = {"status": "seed", "via": None, "reason": None}
            continue
        chosen = next((e for e in mine if e.chosen and e.verified), None)
        if chosen is not None and chosen.target in seeds:
            found[node.node_id] = {"status": "dependent", "via": chosen.target, "reason": None}
        else:
            reason = told.get(node.node_id) or _why(mine)
            found[node.node_id] = {"status": "unresolved", "via": None, "reason": reason}
    return found


def _why(edges: Sequence[Edge]) -> str:
    if any(e.state == "invalidated" for e in edges):
        return "invalidated"
    if any(e.kind == "intra" for e in edges):
        return "all_neighbours_refused"
    return "no_seed_neighbour"
