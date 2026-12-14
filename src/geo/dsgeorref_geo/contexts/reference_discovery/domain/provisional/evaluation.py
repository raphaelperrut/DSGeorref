"""Provisional components against the ground truth (EPIC-054 Lote 4, D9).

The truth of a photo is its footprint: its four corners through the homography of the
Owner's points. Two photos are true neighbours when they are of the same strip (the
leakage group in the corpus) and their footprints overlap by at least `min_overlap` of the
smaller one; photos of different strips must never be joined, even where strips overlap
side by side (counted apart). Measured:
- links: of the pairs the clues joined, how many are true neighbours (precision), and of the
  true neighbours, how many were joined (recall);
- components: of the true neighbours, how many ended in one component (recall), and of the
  pairs in one component, how many are connected by true neighbours (purity);
- photos of different strips in one component (must be zero);
- per source: of the pairs it gave a clue for, how many are true neighbours, and of the
  conflicts, how many are truly apart.
Only ids, counts and overlaps: never a point or an image.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations
from typing import Any

from .document import ProvisionalComponents
from .model import SOURCES

Quad = Sequence[tuple[float, float]]


def _area(polygon: Sequence[tuple[float, float]]) -> float:
    total = 0.0
    for (x0, y0), (x1, y1) in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
        total += x0 * y1 - x1 * y0
    return abs(total) / 2


def _clip(
    subject: list[tuple[float, float]],
    edge: tuple[tuple[float, float], tuple[float, float]],
    sign: float,
) -> list[tuple[float, float]]:
    (ax, ay), (bx, by) = edge

    def side(p: tuple[float, float]) -> float:
        return sign * ((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax))

    out: list[tuple[float, float]] = []
    for i, current in enumerate(subject):
        previous = subject[i - 1]
        inside, was = side(current) >= 0, side(previous) >= 0
        if inside != was:
            t = side(previous) / (side(previous) - side(current))
            out.append(
                (
                    previous[0] + t * (current[0] - previous[0]),
                    previous[1] + t * (current[1] - previous[1]),
                )
            )
        if inside:
            out.append(current)
    return out


def overlap(a: Quad, b: Quad) -> float:
    """The share of the smaller convex quadrilateral that the other covers."""
    clipped = list(a)
    sign = (
        1.0
        if sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(b, [*b[1:], b[0]], strict=True)) > 0
        else -1.0
    )
    for i in range(len(b)):
        if not clipped:
            return 0.0
        clipped = _clip(clipped, (b[i], b[(i + 1) % len(b)]), sign)
    smaller = min(_area(a), _area(b))
    return 0.0 if len(clipped) < 3 or smaller <= 0 else float(min(1.0, _area(clipped) / smaller))


def _connected(nodes: Iterable[str], pairs: set[frozenset[str]]) -> dict[str, int]:
    label: dict[str, int] = {}
    for start in sorted(nodes):
        if start in label:
            continue
        label[start], stack = len(label), [start]
        while stack:
            node = stack.pop()
            for pair in pairs:
                if node in pair:
                    (other,) = pair - {node}
                    if other not in label:
                        label[other] = label[start]
                        stack.append(other)
    return label


def _named(pairs: set[frozenset[str]], overlaps: Mapping[frozenset[str], float]) -> list[Any]:
    return [{"a": min(p), "b": max(p), "overlap": overlaps[p]} for p in sorted(pairs, key=sorted)]


def _ratio(hit: int, total: int) -> float | None:
    return None if total == 0 else round(hit / total, 4)


def _sources(read: ProvisionalComponents, truth: set[frozenset[str]], judged: set[str]) -> Any:
    found = {}
    for source in SOURCES:
        said = [
            k
            for k in read.links
            if {k.a, k.b} <= judged and any(c.source == source and c.value > 0 for c in k.clues)
        ]
        apart = [
            k
            for k in read.links
            if {k.a, k.b} <= judged and any(c.source == source and c.conflict for c in k.clues)
        ]
        found[source] = {
            "pairs": len(said),
            "precision": _ratio(sum(k.pair in truth for k in said), len(said)),
            "conflicts": len(apart),
            "conflicts_truly_apart": sum(k.pair not in truth for k in apart),
        }
    return found


Pairs = set[frozenset[str]]


def _truth(
    judged: set[str], footprints: Mapping[str, Quad], strips: Mapping[str, Any], share: float
) -> tuple[dict[frozenset[str], float], Pairs, int]:
    """The overlaps of every two photos, the true neighbours and the overlaps across strips."""
    overlaps = {
        frozenset((a, b)): round(overlap(footprints[a], footprints[b]), 4)
        for a, b in combinations(sorted(judged), 2)
    }
    same = {p for p in overlaps if strips.get(min(p)) == strips.get(max(p))}
    truth = {pair for pair, found in overlaps.items() if found >= share and pair in same}
    across = sum(1 for pair, found in overlaps.items() if found >= share and pair not in same)
    return overlaps, truth, across


def _components(read: ProvisionalComponents, judged: set[str], truth: Pairs) -> Any:
    group = {n: g.component_id for g in read.components for n in g.nodes}
    pairs = (frozenset(p) for p in combinations(sorted(judged), 2))
    together = {p for p in pairs if group[min(p)] == group[max(p)]}
    label = _connected(judged, truth)
    sizes = Counter(group[n] for n in judged)
    report = {
        "count": len(sizes),
        "sizes": sorted(sizes.values(), reverse=True),
        "recall": _ratio(len(together & truth), len(truth)),
        "purity": _ratio(sum(label[min(p)] == label[max(p)] for p in together), len(together)),
    }
    wrong = {p for p in together - truth if label[min(p)] != label[max(p)]}
    return report, together, wrong


def evaluate(
    read: ProvisionalComponents,
    footprints: Mapping[str, Quad],
    strips: Mapping[str, str | None],
    min_overlap: float,
) -> dict[str, Any]:
    """`footprints`: the true footprint of each photo with ground truth (same CRS)."""
    judged = {p.node_id for p in read.photos if p.node_id in footprints}
    overlaps, truth, across = _truth(judged, footprints, strips, min_overlap)
    joined = {k.pair for k in read.links if read.profile.joins(k) and k.pair <= judged}
    components, together, wrong = _components(read, judged, truth)
    mixed = [sorted(p) for p in together if strips.get(min(p)) != strips.get(max(p))]
    return {
        "photos": len(read.photos),
        "photos_with_truth": len(judged),
        "min_overlap": min_overlap,
        "true_neighbours": len(truth),
        "overlaps_across_strips": across,
        "links": {
            "joined": len(joined),
            "precision": _ratio(len(joined & truth), len(joined)),
            "recall": _ratio(len(joined & truth), len(truth)),
        },
        "components": components,
        "different_strips_together": sorted(mixed),
        "sources": _sources(read, truth, judged),
        "missed": _named(truth - together, overlaps),
        "wrongly_together": _named(wrong, overlaps),
    }
