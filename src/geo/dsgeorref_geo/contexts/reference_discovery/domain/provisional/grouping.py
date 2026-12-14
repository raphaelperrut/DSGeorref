"""From links and corrections to components (D4, D7).

The pairs a link joins (no conflict, score at the threshold) are automatic; a pair in
conflict, or that a person said are not neighbours, must stay apart. A person's corrections
apply in order: `merge` joins two photos (and takes back an earlier `not_neighbours`),
`not_neighbours` keeps two apart, `split` cuts every pair between its photos and the rest,
`move` cuts every pair of its photo and joins it to its destination.

Components are then built: first the person's pairs, always; then the automatic ones, the
strongest first, each only if it does not put in one component two photos that must stay
apart, even through other photos. A photo with no pair stands alone.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from .errors import ComponentsError
from .model import Correction, Link, Photo
from .profile import ComponentsProfile

Pair = frozenset[str]


@dataclass(frozen=True)
class Group:
    component_id: str
    nodes: tuple[str, ...]


@dataclass
class Pairs:
    automatic: dict[Pair, float] = field(default_factory=dict)  # pair: score
    manual: set[Pair] = field(default_factory=set)
    apart: set[Pair] = field(default_factory=set)


def joined(
    profile: ComponentsProfile, links: Iterable[Link], corrections: Sequence[Correction]
) -> Pairs:
    links = list(links)
    pairs = Pairs(
        {k.pair: profile.score(k) for k in links if profile.joins(k)},
        set(),
        {k.pair for k in links if k.conflict},
    )
    for fix in corrections:
        _apply(pairs, fix)
    return pairs


def _apply(pairs: Pairs, fix: Correction) -> None:
    if fix.kind in ("merge", "not_neighbours"):
        pair = frozenset(fix.nodes)
        together = fix.kind == "merge"
        (pairs.manual.add if together else pairs.manual.discard)(pair)
        (pairs.apart.discard if together else pairs.apart.add)(pair)
        if not together:
            pairs.automatic.pop(pair, None)
        return
    leaving = set(fix.nodes)
    for pair in [*pairs.automatic, *pairs.manual]:
        if len(pair & leaving) == 1 or (fix.kind == "move" and pair & leaving):
            pairs.automatic.pop(pair, None)
            pairs.manual.discard(pair)
    if fix.to is not None:
        pair = frozenset((fix.nodes[0], fix.to))
        pairs.manual.add(pair)
        pairs.apart.discard(pair)


def group(photos: Sequence[Photo], pairs: Pairs) -> tuple[Group, ...]:
    parent = {p.node_id: p.node_id for p in photos}
    if any(not pair <= parent.keys() for pair in (*pairs.automatic, *pairs.manual)):
        raise ComponentsError("par com foto desconhecida")

    def root(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def kept_apart(a: str, b: str) -> bool:
        sides = {root(a), root(b)}
        return any({root(x) for x in pair} == sides for pair in pairs.apart)

    for pair in sorted(pairs.manual, key=sorted):
        a, b = sorted(pair)
        parent[root(a)] = root(b)
    for pair, _ in sorted(pairs.automatic.items(), key=lambda i: (-i[1], sorted(i[0]))):
        a, b = sorted(pair)
        if root(a) != root(b) and not kept_apart(a, b):
            parent[root(a)] = root(b)
    found: dict[str, list[str]] = {}
    for node in sorted(parent):
        found.setdefault(root(node), []).append(node)
    made = [Group(f"componente-{nodes[0]}", tuple(nodes)) for nodes in found.values()]
    return tuple(sorted(made, key=lambda g: g.component_id))
