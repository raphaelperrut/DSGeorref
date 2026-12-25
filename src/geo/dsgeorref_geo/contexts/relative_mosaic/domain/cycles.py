"""Do the overlaps of a relative mosaic close? (EPIC-101, ADR-075, REQ-RMV-002).

Going around a cycle of overlaps must bring a photo back onto itself. The gap (median over a
grid of the first photo, work pixels) is the closure of the cycle; it needs no alignment, so
it judges the evidence and not the solution. Two kinds are measured, each with a budget:
- **local**: the triangles, three photos that overlap two by two;
- **long**: the cycle each overlap outside the maximum spanning tree closes through the tree,
  the longest first; these show the drift that adds up across the lot.
When a budget leaves cycles out, the sample is spread evenly over the ordered list: the same
input always gives the same sample. The worst cycles are listed with their photos, and an
overlap none of whose measured cycles closes within the limit is a suspect.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .graph import Edge, Matrix, adjacency, tree_parents
from .quality import grid

WORST = 10


@dataclass(frozen=True)
class Closure:
    photos: tuple[str, ...]
    gap_px: float


def _step(edge: Edge, start: str) -> Matrix:
    """Work pixels of `start` -> work pixels of the other photo of the overlap."""
    if edge.a == start:
        return edge.homography
    inverse: Matrix = np.linalg.inv(edge.homography)
    return inverse


def closure(
    photos: Sequence[str],
    adj: Mapping[str, Mapping[str, Edge]],
    sizes: Mapping[str, tuple[float, float]],
) -> Closure:
    around = np.eye(3)
    for here, there in zip(photos, [*photos[1:], photos[0]], strict=True):
        around = _step(adj[here][there], here) @ around
    points = grid(sizes[photos[0]])
    back = around @ points
    gap = np.hypot(*(back[:2] / back[2] - points[:2]))
    return Closure(tuple(photos), float(np.median(gap)))


def triangles(adj: Mapping[str, Mapping[str, Edge]]) -> list[tuple[str, ...]]:
    return [
        (a, b, c)
        for a in sorted(adj)
        for b in sorted(n for n in adj[a] if n > a)
        for c in sorted(n for n in adj[b] if n > b and n in adj[a])
    ]


def long_cycles(part: Sequence[str], edges: Sequence[Edge]) -> list[tuple[str, ...]]:
    """The cycles of four or more photos that each overlap closes through the tree."""
    parents = tree_parents(part, edges)
    found = []
    for edge in edges:
        up: list[list[str]] = []
        for start in (edge.a, edge.b):
            path = [start]
            while parents[path[-1]] is not None:
                path.append(str(parents[path[-1]]))
            up.append(path)
        left, right = up
        while len(left) > 1 and len(right) > 1 and left[-2] == right[-2]:
            left.pop()
            right.pop()
        cycle = (*left, *reversed(right[:-1]))
        if len(cycle) > 3:
            found.append(cycle)
    return sorted(found, key=lambda c: (-len(c), c))


def _sample(cycles: Sequence[tuple[str, ...]], budget: int) -> list[tuple[str, ...]]:
    if len(cycles) <= budget:
        return list(cycles)
    return [cycles[int(k * len(cycles) / budget)] for k in range(budget)]


def _summary(found: Sequence[Closure], every: int) -> dict[str, Any]:
    gaps = [c.gap_px for c in found]
    worst = sorted(found, key=lambda c: (-c.gap_px, c.photos))[:WORST]
    return {
        "cycles": every,
        "measured": len(found),
        "p50_px": round(float(np.percentile(gaps, 50)), 3) if gaps else None,
        "p95_px": round(float(np.percentile(gaps, 95)), 3) if gaps else None,
        "max_px": round(max(gaps), 3) if gaps else None,
        "worst": [{"photos": list(c.photos), "gap_px": round(c.gap_px, 3)} for c in worst],
    }


def measure(
    part: Sequence[str],
    edges: Sequence[Edge],
    sizes: Mapping[str, tuple[float, float]],
    budgets: tuple[int, int],
    limit: float,
) -> dict[str, Any]:
    """`budgets`: how many local and how many long cycles are measured at most."""
    adj = adjacency(part, edges)
    each = {"local": triangles(adj), "long": long_cycles(part, edges)}
    document: dict[str, Any] = {}
    best: dict[tuple[str, str], float] = {}
    for (kind, cycles), budget in zip(each.items(), budgets, strict=True):
        found = [closure(c, adj, sizes) for c in _sample(cycles, budget)]
        document[kind] = _summary(found, len(cycles))
        for cycle in found:
            for here, there in zip(cycle.photos, [*cycle.photos[1:], cycle.photos[0]], strict=True):
                key = (min(here, there), max(here, there))
                best[key] = min(best.get(key, np.inf), cycle.gap_px)
    suspects = [
        {"a": a, "b": b, "best_gap_px": round(gap, 3)}
        for (a, b), gap in sorted(best.items(), key=lambda kv: -kv[1])
        if gap > limit
    ]
    return {**document, "suspects": suspects}
