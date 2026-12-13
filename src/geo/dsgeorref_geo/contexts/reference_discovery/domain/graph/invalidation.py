"""Invalidation (ADR-063): when the candidate, the verdict or the approval of a photo is no
longer the one the graph recorded, its edges and every edge leaning on it are invalidated,
and so are the edges leaning on every photo that depended on it, down the graph. Nothing is
deleted: the edges stay, with the reason, so the graph says what was lost and why."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from .model import Edge, Node

Current = Mapping[str, tuple[str | None, str | None]]  # node: (candidate, verdict) SHA-256


def changed(nodes: Sequence[Node], current: Current) -> dict[str, str]:
    """The photos whose inputs changed, with what changed."""
    found = {}
    for node in nodes:
        candidate, verdict = current.get(node.node_id, (None, None))
        if candidate != node.candidate_sha256:
            found[node.node_id] = "candidate_changed"
        elif verdict != node.verdict_sha256:
            found[node.node_id] = "verdict_changed"
    return found


def invalidate(edges: Sequence[Edge], reasons: Mapping[str, str]) -> tuple[Edge, ...]:
    """The edges again: those from a changed photo, and those leaning on a changed photo or
    on one whose chosen edge was invalidated, down the graph. A dependent's other attempts,
    through neighbours that did not change, stay as they were: its own inputs did not
    change, and a new attempt may choose among them."""
    leaned = dict(reasons)  # photos that can no longer be leaned on
    result = list(edges)
    grew = True
    while grew:
        grew = False
        for index, edge in enumerate(result):
            if edge.state == "invalidated":
                continue
            if edge.source in reasons:
                why, origin = reasons[edge.source], edge.source
            elif edge.target in leaned:
                why, origin = leaned[edge.target], edge.target
            else:
                continue
            result[index] = replace(edge, state="invalidated", reason=f"{why}:{origin}")
            if edge.chosen and edge.source not in leaned:
                leaned[edge.source] = "depends_on_invalidated"
                grew = True
    return tuple(result)
