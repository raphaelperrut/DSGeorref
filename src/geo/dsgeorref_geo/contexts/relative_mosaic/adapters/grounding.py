"""The joint adjustment of a component to the ground (EPIC-099, ADR-076 D2, REQ-ANC-002).

Every photo keeps a homography of its own, from its work pixels to the ground; nothing forces
the mosaic to be one rigid sheet. Three things pull at once (jointly.py), each divided by how
far it may be off: the anchors (sigma of each), the overlaps (`sigma_overlap_px`, only where the
two photos really overlap), and the shape of a vertical photo (`shape_ratio`, `tilt_ratio`),
without which a photo far from any anchor could bend freely.

An anchored photo that contradicts the rest loses weight as it disagrees; one that is still off
by more than `max_sigmas`, or that only fits by bending the photos (`max_bend_sigmas`), leaves,
and the rest is solved again. The overlaps keep their weight: the relative mosaic already gave
up the bad ones, and a photo hangs from so few that one false anchor would otherwise tear it
off instead of leaving. Two or more that contradict the rest but agree with each other mean
that the mosaic, not them, is wrong: the component is split between the two sides, and each is
solved alone.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..domain.anchoring import AnchoringProfile
from ..domain.anchors import HOLDING, Anchor
from ..domain.graph import Edge, Matrix, components, spanning_tree
from .adjusting import projected
from .jointly import ALIKE, Frame, Joint, Pull, Sizes, overlap_pull, shape, start_of

TRIED = 12  # anchored photos tried out, one by one, when something does not fit
Given = tuple[Sequence[Edge], Mapping[str, Sequence[Anchor]], Sizes, int, AnchoringProfile]


@dataclass(frozen=True)
class Grounded:
    """A part solved: the photos, their homographies (work pixels to east, north), how far the
    centre of each may be off, and the anchored photos and overlaps that were set aside."""

    photos: list[str]
    to_ground: dict[str, Matrix] = field(default_factory=dict)
    uncertainty_m: dict[str, float] = field(default_factory=dict)
    anchored: list[str] = field(default_factory=list)
    quarantined: list[dict[str, Any]] = field(default_factory=list)
    overlap_sigmas: float = 0.0
    bend_sigmas: float = 0.0


def _measured(
    anchors: Mapping[str, Sequence[Anchor]], held: Sequence[str], scale: int
) -> tuple[dict[str, Matrix], dict[str, Matrix]]:
    """The anchors of each photo: their work pixels, and where they are on the ground."""
    pixels = {n: np.array([a.pixel for a in anchors[n]], np.float64) / scale for n in held}
    return pixels, {n: np.array([a.ground for a in anchors[n]], np.float64) for n in held}


def _laid(part: Sequence[str], given: Given, held: Sequence[str]) -> tuple[Any, ...]:
    """The part before it is solved: the frame, the pulls (the overlaps, then the photos of
    `held`), and every photo where the mosaic alone would put it."""
    edges, anchors, sizes, scale, profile = given
    inside = [e for e in edges if e.a in part and e.b in part]
    _, root = spanning_tree(part, inside)
    index = {n: k for k, n in enumerate(part)}
    pixels, ground = _measured(anchors, held, scale)
    start = start_of(root, {n: (pixels[n], ground[n] * [1, -1]) for n in held})
    # the start is in the root's pixels; its stretch says how wide one is
    frame = Frame(np.vstack(list(ground.values())), float(np.hypot(start[0, 0], start[1, 0])))
    pulls = [overlap_pull(e, index, sizes, profile.sigma_overlap_px) for e in inside]
    for name in held:
        sigma = np.array([a.sigma_m for a in anchors[name]]) / frame.unit
        here = np.vstack([pixels[name].T, np.ones(len(pixels[name]))])
        alike = np.sqrt(min(1.0, ALIKE / len(sigma)))
        pulls.append(Pull(index[name], here, alike / sigma, target=frame.of(ground[name])))
    south = np.linalg.inv(frame.back() * np.array([[1.0], [-1.0], [1.0]]))
    first = [south @ start @ root[n] for n in part]
    params = np.stack([(m / m[2, 2]).ravel()[:8] for m in first])
    return frame, pulls, params, len(inside)


@dataclass(frozen=True)
class Solved:
    """A part solved with some anchored photos: how many sigmas each of them is off, the worst
    overlap, how far the most bent photo is from a vertical one, and what it all costs."""

    frame: Frame
    params: Matrix
    joint: Joint
    off: dict[str, float]
    worst: float
    bend: float
    cost: float


def solve_part(part: Sequence[str], given: Given, held: Sequence[str], soft: bool = True) -> Solved:
    frame, pulls, params, overlaps = _laid(part, given, held)
    joint = Joint(pulls, [given[2][n] for n in part], given[4])
    even = [1.0] * len(pulls)
    params = joint.robust(params) if soft else joint.solve(params, even)
    off = {n: p.size(params) for n, p in zip(held, pulls[overlaps:], strict=True)}
    worst = max((p.size(params) for p in pulls[:overlaps]), default=0.0)
    bend = float(np.max(np.abs(shape(params, joint.sizes, joint.profile)[0])))
    return Solved(frame, params, joint, off, worst, bend, joint.cost(params, even))


def _sides(part: Sequence[str], edges: Sequence[Edge], ours: Sequence[str],
           theirs: Sequence[str]) -> list[list[str]]:  # fmt: skip
    """The part cut between two sets of photos: each photo goes with the nearest one."""
    side = dict.fromkeys(ours, 0) | dict.fromkeys(theirs, 1)
    todo = list(side)
    beside: dict[str, set[str]] = {n: set() for n in part}
    for edge in edges:
        if edge.a in beside and edge.b in beside:
            beside[edge.a].add(edge.b)
            beside[edge.b].add(edge.a)
    for name in todo:  # grows as it goes
        for other in sorted(beside[name] - set(side)):
            side[other] = side[name]
            todo.append(other)
    halves = [[n for n in part if side.get(n) == k] for k in (0, 1)]
    return [p for half in halves for p in components(half, [
        e for e in edges if e.a in half and e.b in half])]  # fmt: skip


def _enough(anchors: Mapping[str, Sequence[Anchor]], held: Sequence[str]) -> bool:
    """Whether what holds the photos, leaving readings out, says how a mosaic lies: two points."""
    return sum(a.kind in HOLDING for n in held for a in anchors[n]) >= 2


def _agree(part: Sequence[str], given: Given, out: Sequence[str]) -> bool:
    """Whether the photos set aside agree with each other, with no help from the others."""
    if len(out) < 2 or not _enough(given[1], out):
        return False
    return max(solve_part(part, given, out).off.values()) <= given[4].max_sigmas


def _culprit(part: Sequence[str], given: Given, off: Mapping[str, float]) -> str | None:
    """The anchored photo to set aside: the one without which the rest agrees best. The one
    farthest off may be an innocent neighbour of a wrong one that bent the mosaic to itself. With
    many of them, only the ones farthest off are tried. None when no other could do alone."""
    doubtful = [n for n in off if _enough(given[1], [m for m in off if m != n])]
    if not doubtful:
        return None
    doubtful = sorted(doubtful, key=lambda n: (-off[n], n))[:TRIED]
    return min(doubtful, key=lambda n: (
        solve_part(part, given, [m for m in off if m != n], soft=False).cost, n))  # fmt: skip


def _rows(out: Mapping[str, float]) -> list[dict[str, Any]]:
    return [{"photo": n, "sigmas": round(s, 2)} for n, s in sorted(out.items())]


def _finished(part: Sequence[str], given: Given, held: Sequence[str],
              out: Mapping[str, float]) -> Grounded:  # fmt: skip
    solved = solve_part(part, given, held)
    frame, params, joint = solved.frame, solved.params, solved.joint
    normal, _ = joint.normal(params, [1.0] * len(joint.pulls))
    spread = np.linalg.inv(normal)
    back, matrices, unsure = frame.back(), {}, {}
    for k, name in enumerate(part):
        matrix = back @ np.append(params[k], 1.0).reshape(3, 3)
        matrices[name] = matrix / matrix[2, 2]
        width, height = given[2][name]
        slope = projected(params[k], np.array([[width / 2], [height / 2], [1.0]]))[1][0]
        block = spread[8 * k : 8 * k + 8, 8 * k : 8 * k + 8]
        unsure[name] = float(np.sqrt(np.trace(slope @ block @ slope.T)) * frame.unit)
    return Grounded(
        list(part),
        matrices,
        unsure,
        list(held),
        _rows(out),
        round(solved.worst, 2),
        round(solved.bend, 2),
    )


def _settled(
    part: Sequence[str], given: Given, held: Sequence[str]
) -> tuple[list[str], dict[str, float]]:
    """The anchored photos that agree, and the ones set aside with how far off each was."""
    kept = list(held)
    out: dict[str, float] = {}
    while True:
        solved = solve_part(part, given, kept)
        fits = max(*solved.off.values(), solved.worst) <= given[4].max_sigmas
        if fits and solved.bend <= given[4].max_bend_sigmas:
            return kept, out
        gone = _culprit(part, given, solved.off)
        if gone is None:
            return [], out | solved.off
        out[gone] = solved.off[gone]
        kept.remove(gone)


def ground(part: Sequence[str], given: Given) -> list[Grounded]:
    """The component on the ground: one part, or several when it did not close."""
    anchors = given[1]
    held = [n for n in part if anchors.get(n)]
    if not _enough(anchors, held):
        return [Grounded(list(part))]
    kept, out = _settled(part, given, held)
    if kept and _agree(part, given, sorted(out)):
        sides = _sides(part, given[0], kept, sorted(out))
        return [each for side in sides for each in ground(side, given)]
    if len(kept) <= len(out):  # as many against as for: nobody knows who is right
        return [Grounded(list(part), quarantined=_rows(out | dict.fromkeys(kept, 0.0)))]
    return [_finished(part, given, kept, out)]
