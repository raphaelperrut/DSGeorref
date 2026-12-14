"""From links and corrections to components (D4, D7).

The joined pairs are the links that join (no conflict, score at the threshold), then the
corrections in order: `not_neighbours` cuts a pair, `merge` adds one, `split` cuts every
pair between its photos and the rest, `move` cuts every pair of its photo and adds the one
to its destination. Components are the connected parts; a photo with no pair stands alone.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .errors import ComponentsError
from .model import Correction, Link, Photo
from .profile import ComponentsProfile


@dataclass(frozen=True)
class Group:
    component_id: str
    nodes: tuple[str, ...]


def joined(
    profile: ComponentsProfile, links: Iterable[Link], corrections: Sequence[Correction]
) -> set[frozenset[str]]:
    pairs = {link.pair for link in links if profile.joins(link)}
    for fix in corrections:
        _apply(pairs, fix)
    return pairs


def _apply(pairs: set[frozenset[str]], fix: Correction) -> None:
    if fix.kind in ("merge", "not_neighbours"):
        pair = frozenset(fix.nodes)
        (pairs.add if fix.kind == "merge" else pairs.discard)(pair)
        return
    leaving = set(fix.nodes)
    cut = {p for p in pairs if len(p & leaving) == 1 or (fix.kind == "move" and p & leaving)}
    pairs.difference_update(cut)
    if fix.to is not None:
        pairs.add(frozenset((fix.nodes[0], fix.to)))


def group(photos: Sequence[Photo], pairs: Iterable[frozenset[str]]) -> tuple[Group, ...]:
    parent = {p.node_id: p.node_id for p in photos}

    def root(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for pair in pairs:
        a, b = sorted(pair)
        if a not in parent or b not in parent:
            raise ComponentsError(f"par {a}-{b} com foto desconhecida")
        parent[root(a)] = root(b)
    found: dict[str, list[str]] = {}
    for node in sorted(parent):
        found.setdefault(root(node), []).append(node)
    made = [Group(f"componente-{nodes[0]}", tuple(nodes)) for nodes in found.values()]
    return tuple(sorted(made, key=lambda g: g.component_id))
