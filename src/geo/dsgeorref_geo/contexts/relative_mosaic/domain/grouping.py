"""A large relative mosaic in smaller ones, for the national search (EPIC-101, ADR-075).

The whole lot in one mosaic is searched worse than parts of it: one mosaic gives one answer,
that nothing confirms, and its shape drifts with every photo added. So each component larger
than `max_photos` is cut into groups of about `target_photos` neighbouring photos. The groups
grow from photos far from each other: at each step the smallest group takes, among the photos
it overlaps, the one nearest to its middle, so a group always holds together; then each group
starts again from its middle photo, until nothing changes.

Neighbouring groups then share photos: each group also takes, from every group beside it, the
`shared_photos` that overlap it most. Two groups found apart in Brazil must put the photos they
share in the same place, which is what locating.py checks.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .graph import Edge, adjacency

Centre = tuple[float, float]
ROUNDS = 10


@dataclass(frozen=True)
class Group:
    """`own`: the photos this group answers for; `shared`: the ones it borrows."""

    own: tuple[str, ...]
    shared: tuple[str, ...]

    @property
    def photos(self) -> list[str]:
        return sorted((*self.own, *self.shared))


def _middle(photos: Sequence[str], centres: Mapping[str, Centre]) -> Centre:
    xs, ys = zip(*(centres[p] for p in photos), strict=True)
    return sum(xs) / len(xs), sum(ys) / len(ys)


def _seeds(part: Sequence[str], centres: Mapping[str, Centre], count: int) -> list[str]:
    """Photos far from each other: each one the farthest from the ones before."""
    middle = _middle(part, centres)
    seeds = [max(sorted(part), key=lambda p: math.dist(centres[p], middle))]
    while len(seeds) < count:
        seeds.append(
            max(sorted(part), key=lambda p: min(math.dist(centres[p], centres[s]) for s in seeds))
        )
    return seeds


def _grown(
    seeds: Sequence[str], beside: Mapping[str, Sequence[str]], centres: Mapping[str, Centre]
) -> list[list[str]]:
    groups = [[s] for s in seeds]
    free = set(beside) - set(seeds)
    while free:
        reach = [sorted({q for p in g for q in beside[p] if q in free}) for g in groups]
        able = [k for k, found in enumerate(reach) if found]
        if not able:  # not of this component: the caller never gives such a photo
            break
        k = min(able, key=lambda i: (len(groups[i]), i))
        middle = _middle(groups[k], centres)
        photo = min(reach[k], key=lambda p: (math.dist(centres[p], middle), p))
        groups[k].append(photo)
        free.remove(photo)
    return groups


def cut(
    part: Sequence[str], edges: Sequence[Edge], centres: Mapping[str, Centre], count: int
) -> list[list[str]]:
    """The component in `count` groups that hold together."""
    adj = adjacency(part, [e for e in edges if e.a in part and e.b in part])
    beside = {p: sorted(adj[p]) for p in part}
    groups = _grown(_seeds(part, centres, count), beside, centres)
    best = groups
    for _ in range(ROUNDS):
        seeds = []
        for group in groups:
            middle = _middle(group, centres)
            seeds.append(min(sorted(group), key=lambda p: math.dist(centres[p], middle)))
        groups = _grown(seeds, beside, centres)
        if max(map(len, groups)) < max(map(len, best)):
            best = groups
    return sorted(sorted(g) for g in best)


def _links(photo: str, group: Sequence[str], edges: Sequence[Edge]) -> int:
    """Inliers between a photo and the photos of a group."""
    inside = set(group)
    return sum(
        e.inliers
        for e in edges
        if (e.a == photo and e.b in inside) or (e.b == photo and e.a in inside)
    )


def grouped(
    part: Sequence[str],
    edges: Sequence[Edge],
    centres: Mapping[str, Centre],
    target: int,
    largest: int,
    shared: int,
) -> list[Group]:
    """The groups of one component; one group when it is not larger than `largest`."""
    if len(part) <= largest:
        return [Group(tuple(sorted(part)), ())]
    owns = cut(part, edges, centres, max(2, round(len(part) / target)))
    groups = []
    for k, own in enumerate(owns):
        borrowed: set[str] = set()
        for j, other in enumerate(owns):
            ranked = sorted(
                ((_links(p, own, edges), p) for p in other), key=lambda r: (-r[0], r[1])
            )
            borrowed |= {p for links, p in ranked[:shared] if links and j != k}
        groups.append(Group(tuple(own), tuple(sorted(borrowed))))
    return groups
