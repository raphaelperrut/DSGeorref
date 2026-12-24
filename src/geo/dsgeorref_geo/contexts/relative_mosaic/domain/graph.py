"""The overlap graph of a set of photos (EPIC-098, ADR-073, ADR-049, REQ-MOS-003).

Nodes are photos; an edge is an overlap with direct pairwise evidence: the inliers and the
homography from one photo's work pixels to the other's. Only edges with at least the
profile's inliers count. The graph is then:
- split at weak bridges: an edge whose removal disconnects the graph and whose inliers are
  below `min_bridge_inliers` holds two parts together on too little evidence, so it is
  dropped and each part becomes its own mosaic;
- cut into connected components: each component of two or more photos is a mosaic; a photo
  alone is left out with its reason, and the rest goes on (REQ-MOS-001);
- given a maximum spanning tree per component, from its best-connected photo (the root),
  which initialises the global alignment.
"""

import heapq
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Matrix = NDArray[np.float64]


@dataclass(frozen=True)
class Edge:
    a: str
    b: str
    inliers: int
    homography: Matrix  # work pixels of a -> work pixels of b


def adjacency(nodes: Iterable[str], edges: Sequence[Edge]) -> dict[str, dict[str, Edge]]:
    adj: dict[str, dict[str, Edge]] = {n: {} for n in nodes}
    for edge in edges:
        adj[edge.a][edge.b] = edge
        adj[edge.b][edge.a] = edge
    return adj


def bridges(nodes: Iterable[str], edges: Sequence[Edge]) -> list[Edge]:
    """Edges whose removal disconnects their component (Tarjan, iterative)."""
    adj = adjacency(nodes, edges)
    order: dict[str, int] = {}
    low: dict[str, int] = {}
    found: list[Edge] = []
    for start in adj:
        if start in order:
            continue
        order[start] = low[start] = len(order)
        stack = [(start, "", iter(adj[start]))]
        while stack:
            node, parent, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                if parent:
                    low[parent] = min(low[parent], low[node])
                    if low[node] > order[parent]:
                        found.append(adj[parent][node])
            elif child == parent:
                continue
            elif child in order:
                low[node] = min(low[node], order[child])
            else:
                order[child] = low[child] = len(order)
                stack.append((child, node, iter(adj[child])))
    return found


def components(nodes: Iterable[str], edges: Sequence[Edge]) -> list[list[str]]:
    """Connected components, each sorted, the largest first (ties: by first name)."""
    adj = adjacency(nodes, edges)
    seen: set[str] = set()
    parts = []
    for start in sorted(adj):
        if start in seen:
            continue
        part, todo = [], [start]
        seen.add(start)
        while todo:
            node = todo.pop()
            part.append(node)
            for other in adj[node]:
                if other not in seen:
                    seen.add(other)
                    todo.append(other)
        parts.append(sorted(part))
    return sorted(parts, key=lambda p: (-len(p), p[0]))


def strong(edges: Sequence[Edge], nodes: Iterable[str], min_bridge: int) -> list[Edge]:
    """The edges without the weak bridges (repeated until none is left)."""
    kept = list(edges)
    names = list(nodes)
    while True:
        weak = [e for e in bridges(names, kept) if e.inliers < min_bridge]
        if not weak:
            return kept
        drop = min(weak, key=lambda e: (e.inliers, e.a, e.b))
        kept = [e for e in kept if e is not drop]


def tree_parents(part: Sequence[str], edges: Sequence[Edge]) -> dict[str, str | None]:
    """The maximum spanning tree from the root (most inliers in total): each photo and the
    one it hangs from, None for the root, in the order the tree grew."""
    adj = adjacency(part, [e for e in edges if e.a in part and e.b in part])
    root = max(sorted(part), key=lambda n: sum(e.inliers for e in adj[n].values()))
    parents: dict[str, str | None] = {root: None}
    heap: list[tuple[int, str, str, str]] = []

    def push(node: str) -> None:
        for other, edge in adj[node].items():
            if other not in parents:
                heapq.heappush(heap, (-edge.inliers, other, node, f"{edge.a}|{edge.b}"))

    push(root)
    while heap:
        _, node, via, _key = heapq.heappop(heap)
        if node not in parents:
            parents[node] = via
            push(node)
    return parents


def spanning_tree(part: Sequence[str], edges: Sequence[Edge]) -> tuple[str, dict[str, Matrix]]:
    """The root and, per photo, its work pixels -> the root's work pixels through the maximum
    spanning tree."""
    adj = adjacency(part, [e for e in edges if e.a in part and e.b in part])
    to_root: dict[str, Matrix] = {}
    for node, via in tree_parents(part, edges).items():
        if via is None:
            to_root[node] = np.eye(3)
            continue
        edge = adj[node][via]
        step = edge.homography if edge.a == node else np.linalg.inv(edge.homography)
        matrix = to_root[via] @ step
        to_root[node] = matrix / matrix[2, 2]
    return next(iter(to_root)), to_root


def degree(edges: Sequence[Edge]) -> Mapping[str, int]:
    count: dict[str, int] = {}
    for edge in edges:
        count[edge.a] = count.get(edge.a, 0) + 1
        count[edge.b] = count.get(edge.b, 0) + 1
    return count
