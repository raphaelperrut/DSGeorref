"""What one more anchor would change, before anybody places it (EPIC-100 Lote 1, ADR-076 D6,
REQ-ANC-006). The doubt about each photo comes from the normal equations of the joint adjustment
(jointly.py), and an anchor adds to them the same whatever it turns out to say: where on the
photo it is and how sure it is are enough. So the photo to anchor next is the one that takes the
most doubt from the photos still to place, and the next one after it is chosen as if the first
were already there.

A part nothing holds yet is looked at in the mosaic's own frame, with `metres` per work pixel.
"""

from collections.abc import Mapping, Sequence
from math import sqrt
from typing import Any

import numpy as np

from ..domain.graph import Edge, Matrix, spanning_tree
from ..domain.sufficiency import Standing, criteria, worth_it
from .adjusting import projected
from .grounding import Given, Grounded, solve_part
from .jointly import SOFT, Joint, overlap_pull

SPOTS = (0.2, 0.8)  # of the side: four points, one towards each corner
LOOSE = 1e-9  # of each equation: only so that a part nothing holds can be solved


def _loose(photos: Sequence[str], edges: Sequence[Edge], given: Given) -> tuple[Matrix, Joint]:
    """A part nothing holds, where its overlaps alone put each photo."""
    sizes, profile = given[2], given[4]
    _, root = spanning_tree(photos, edges)
    params = np.stack([(root[n] / root[n][2, 2]).ravel()[:8] for n in photos])
    index = {n: k for k, n in enumerate(photos)}
    pulls = [overlap_pull(e, index, sizes, profile.sigma_overlap_px) for e in edges]
    return params, Joint(pulls, [sizes[n] for n in photos], profile)


def _inverse(normal: Matrix, loose: float) -> Matrix:
    scale = 1 / np.sqrt(np.diag(normal))
    even = normal * scale[:, None] * scale + loose * np.eye(len(scale))
    return np.asarray(np.linalg.inv(even) * scale[:, None] * scale)


class Outlook:
    """A part, how sure each photo of it is, and how sure it would be with more anchors."""

    def __init__(self, part: Grounded, given: Given, metres: float) -> None:
        edges, _, sizes, _, profile = given
        self.photos, self.sizes, self.profile = list(part.photos), sizes, profile
        self.edges = [e for e in edges if e.a in part.photos and e.b in part.photos]
        self.held = list(part.anchored) if part.to_ground else []
        self.off: dict[str, float] = {}
        if self.held:
            solved = solve_part(part.photos, given, self.held)
            self.params, joint, self.unit = solved.params, solved.joint, solved.frame.unit
            self.off = solved.off
        else:
            self.params, joint = _loose(self.photos, self.edges, given)
            self.unit = metres
        normal, _ = joint.normal(self.params, [1.0] * len(joint.pulls))
        self.doubt = _inverse(normal, 0.0 if self.held else LOOSE)
        self.centres: dict[str, tuple[float, float]] = {}
        self.slopes: dict[str, Matrix] = {}
        for name, params in zip(self.photos, self.params, strict=True):
            middle = np.array([[sizes[name][0] / 2], [sizes[name][1] / 2], [1.0]])
            at, slope = projected(params, middle)
            self.centres[name] = float(at[0][0]), float(at[0][1])
            self.slopes[name] = slope[0]

    def _block(self, one: str, other: str) -> Matrix:
        a, b = 8 * self.photos.index(one), 8 * self.photos.index(other)
        return self.doubt[a : a + 8, b : b + 8]

    def _added(self, name: str) -> Matrix:
        """What an operator's anchors on the photo add to its equations."""
        width, height = self.sizes[name]
        points = np.array([[u * width, v * height, 1.0] for u in SPOTS for v in SPOTS]).T
        slope = projected(self.params[self.photos.index(name)], points)[1].reshape(-1, 8)
        return np.asarray(slope.T @ slope) * (self.unit / self.profile.sigma("operator")) ** 2

    def _less(self, name: str) -> Matrix:
        added = self._added(name)
        return np.asarray(added @ np.linalg.inv(np.eye(8) + self._block(name, name) @ added))

    def off_m(self, name: str) -> float:
        """How far the centre of the photo may be off."""
        slope = self.slopes[name]
        return float(np.sqrt(np.trace(slope @ self._block(name, name) @ slope.T)) * self.unit)

    def taken(self, name: str, missing: Sequence[str]) -> float:
        """How much of the doubt (square metres, over the missing photos) this one takes away."""
        less, total = self._less(name), 0.0
        for other in missing:
            seen = self.slopes[other] @ self._block(other, name)
            total += float(np.trace(seen @ less @ seen.T))
        return total * self.unit**2

    def add(self, name: str) -> None:
        """As if the photo had been anchored."""
        k = 8 * self.photos.index(name)
        column = self.doubt[:, k : k + 8]
        self.doubt = self.doubt - column @ self._less(name) @ column.T
        self.held.append(name)

    def standing(self, missing: Sequence[str]) -> Standing:
        worst = max((self.off_m(n) for n in missing), default=0.0) if self.held else None
        return Standing(self.centres, list(self.held), missing, worst)

    def anchored(self) -> list[dict[str, Any]]:
        """Each photo that holds the part: how far it disagrees and what it still weighs."""
        return [{"photo": n, "sigmas": round(s, 2), "weight": round(1 / (1 + (s / SOFT) ** 2), 3)}
                for n, s in sorted(self.off.items())]  # fmt: skip


def plan(
    outlook: Outlook, missing: Sequence[str], profile: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], str]:
    """The photos to anchor, one after the other, and why it stops there: `reached`, everything
    passes; `no_gain`, another one would not help; `limit`, as many as one asks at a time."""
    chosen: list[dict[str, Any]] = []
    while True:
        now = outlook.standing(missing)
        rows = criteria(now, outlook.edges, profile)
        if all(r["ok"] for r in rows):
            return chosen, "reached"
        free = sorted(set(outlook.photos) - set(outlook.held))
        if not free:
            return chosen, "no_gain"
        if len(chosen) == profile["max_new"]:
            return chosen, "limit"
        taken = {n: outlook.taken(n, missing) for n in free}
        best = max(free, key=lambda n: (taken[n], n))
        whole = sum(outlook.off_m(n) ** 2 for n in missing)
        gain = 1 - sqrt(max(0.0, 1 - taken[best] / whole)) if whole else 0.0
        if not worth_it(rows, gain, float(profile["min_gain"])):
            return chosen, "no_gain"
        outlook.add(best)
        after = outlook.standing(missing).worst_m
        chosen.append({"photo": best, "gain": round(gain, 3),
                       "worst_before_m": None if now.worst_m is None else round(now.worst_m, 1),
                       "worst_after_m": None if after is None else round(after, 1)})  # fmt: skip
