"""All the clues of a lot, pair by pair (EPIC-054 Lote 2): the cheap sources first
(sequence, metadata, probable areas), then the visual one within its budget, on the pairs
the others already point at, best first. Pairs with no clue at all are not links."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

from .clues import Box, Reading, footprint_clue, metadata_clue, sequence_clue, visual_clue
from .model import Clue, Link, Photo
from .profile import ComponentsProfile


@dataclass(frozen=True)
class Known:
    """What the adapters found about the photos, by node id."""

    readings: Mapping[str, Mapping[str, Reading]]
    areas: Mapping[str, tuple[str, Box]]


def _cheap(a: Photo, b: Photo, known: Known, profile: ComponentsProfile) -> list[Clue]:
    gap = profile.max_sequence_gap
    found = [sequence_clue(a.name, b.name, gap)]
    if a.node_id in known.readings and b.node_id in known.readings:
        found.append(metadata_clue(known.readings[a.node_id], known.readings[b.node_id], gap))
    if a.node_id in known.areas and b.node_id in known.areas:
        found.append(footprint_clue(known.areas[a.node_id], known.areas[b.node_id]))
    return [c for c in found if c is not None]


def gather(
    photos: Sequence[Photo],
    known: Known,
    profile: ComponentsProfile,
    similarity: Callable[[str, str], float] | None,
) -> tuple[list[Link], dict[str, int]]:
    """`similarity(a, b)`: the visual similarity of two photos by node id (None: no visual
    source). Returns the links and the visual budget spent and left."""
    clues = {}
    for a, b in combinations(sorted(photos, key=lambda p: p.node_id), 2):
        found = _cheap(a, b, known, profile)
        if found:
            clues[(a.node_id, b.node_id)] = found
    queue = sorted(clues, key=lambda k: (-profile.score(Link(k[0], k[1], tuple(clues[k]))), k))
    budget = profile.visual_budget if similarity is not None else 0
    for pair in queue[:budget]:
        seen = visual_clue(similarity(*pair)) if similarity is not None else None
        if seen is not None:
            clues[pair].append(seen)
    spent = min(budget, len(queue))
    links = [Link(a, b, tuple(found)) for (a, b), found in sorted(clues.items())]
    return links, {"visual_examined": spent, "visual_not_examined": len(queue) - spent}
