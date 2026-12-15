"""Invalidation (ADR-063, ADR-066): when the candidate, the verdict or, from reference-graph
1.3.0, the camera pose of a photo is no longer the one the graph recorded, its edges and
every edge leaning on it (on any photo of a mosaic, too) are invalidated, and so are the
edges leaning on every photo that depended on it, down the graph. Nothing is deleted: the
edges stay, with the reason, so the graph says what was lost and why."""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from .model import Edge, Node

# node: (candidate, verdict) or (candidate, verdict, pose) SHA-256 as they are now
Current = Mapping[str, tuple[str | None, ...]]


def changed(nodes: Sequence[Node], current: Current) -> dict[str, str]:
    """The photos whose inputs changed, with what changed. The pose counts only where the
    graph recorded one (a seed rendered with the project, EPIC-056)."""
    found = {}
    for node in nodes:
        now = (*current.get(node.node_id, ()), None, None, None)
        candidate, verdict, pose = now[:3]
        if candidate != node.candidate_sha256:
            found[node.node_id] = "candidate_changed"
        elif verdict != node.verdict_sha256:
            found[node.node_id] = "verdict_changed"
        elif node.pose_sha256 is not None and pose != node.pose_sha256:
            found[node.node_id] = "pose_changed"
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
            elif hit := next((n for n in edge.leans_on if n in leaned), None):
                why, origin = leaned[hit], hit  # any photo of a mosaic, too (ADR-066)
            else:
                continue
            result[index] = replace(edge, state="invalidated", reason=f"{why}:{origin}")
            if edge.chosen and edge.source not in leaned:
                leaned[edge.source] = "depends_on_invalidated"
                grew = True
    return tuple(result)
