"""The least squares of the joint adjustment (EPIC-099, ADR-076 D2): what pulls each photo, in
units of how far it may be off, and the solution of all of them at once. Who is right when they
do not agree is decided in grounding.py.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from ..domain.anchoring import AnchoringProfile
from ..domain.graph import Edge, Matrix
from ..domain.quality import grid
from .adjusting import projected

ROUNDS, STEPS = 12, 25
SOFT = 3.0  # sigmas: where a disagreement starts to lose weight
ALIKE = 4.0  # points of an overlap, or anchors of a photo, that count as independent
FIRM = 100  # inliers from which an overlap is as good as any
Sizes = Mapping[str, tuple[float, float]]


@dataclass(frozen=True)
class Pull:
    """One overlap (`b`, `there`) or the anchors of a photo (`target`), in frame units."""

    a: int
    here: Matrix
    weight: Matrix  # one over sigma, per point
    b: int | None = None
    there: Matrix | None = None
    target: Matrix | None = None

    def errors(self, params: Matrix) -> tuple[Matrix, Matrix, Matrix | None]:
        at, da = projected(params[self.a], self.here)
        if self.b is None or self.there is None:
            return at - np.asarray(self.target), da, None
        to, db = projected(params[self.b], self.there)
        return at - to, da, db

    def size(self, params: Matrix) -> float:
        """How many sigmas it is off (the median of its points)."""
        off = np.hypot(*(self.errors(params)[0]).T)
        return float(np.median(off * self.weight))


def similarity(source: Matrix, target: Matrix) -> Matrix:
    """The least-squares turn, stretch and move that takes the points (n x 2) to the others."""
    x, y = source.T
    one, zero = np.ones_like(x), np.zeros_like(x)
    rows = np.vstack([np.stack([x, -y, one, zero], 1), np.stack([y, x, zero, one], 1)])
    a, b, c, d = np.linalg.lstsq(rows, target.T.ravel(), rcond=None)[0]
    return np.array([[a, -b, c], [b, a, d], [0.0, 0.0, 1.0]])


def applied(matrix: Matrix, points: Matrix) -> Matrix:
    u, v, w = matrix @ np.vstack([points.T, np.ones(len(points))])
    return np.stack([u / w, v / w], axis=1)


def start_of(root: Mapping[str, Matrix], held: Mapping[str, tuple[Matrix, Matrix]]) -> Matrix:
    """The mosaic's frame to the ground (east, south): of the answers each anchored photo gives
    alone, and all of them together, the one most of them agree with."""
    laid = {n: applied(root[n], pixels) for n, (pixels, _) in held.items()}
    ground = {n: at for n, (_, at) in held.items()}
    every = np.vstack(list(laid.values())), np.vstack(list(ground.values()))
    tries = [similarity(laid[n], ground[n]) for n in sorted(held) if len(laid[n]) >= 2]
    if len(every[0]) >= 2:
        tries.append(similarity(*every))
    if not tries:
        raise np.linalg.LinAlgError("one point does not say how a mosaic lies")

    def off(matrix: Matrix) -> float:
        return float(np.median([np.median(np.hypot(*(applied(matrix, laid[n]) - ground[n]).T))
                                for n in held]))  # fmt: skip

    return min(tries, key=off)


def overlap_pull(edge: Edge, index: Mapping[str, int], sizes: Sizes, sigma: float) -> Pull:
    points = grid(sizes[edge.a])
    there = edge.homography @ points
    there = there / there[2]
    width, height = sizes[edge.b]
    inside = (there[0] > 0) & (there[0] < width) & (there[1] > 0) & (there[1] < height)
    if inside.sum() >= 4:
        points, there = points[:, inside], there[:, inside]
    count = points.shape[1]
    firm = np.sqrt(min(1.0, edge.inliers / FIRM) * min(1.0, ALIKE / count)) / sigma
    return Pull(index[edge.a], points, np.full(count, firm), index[edge.b], there)


def shape(
    params: Matrix, sizes: Sequence[tuple[float, float]], profile: AnchoringProfile
) -> tuple[Matrix, Matrix]:
    """The pull of every photo to a vertical one: errors and derivative (photos x 4, x 4 x 8)."""
    a, b, _, d, e, _, g, h = params.T
    wide, high = np.asarray(sizes, np.float64).T
    square, tilt = profile.shape_ratio, profile.tilt_ratio
    errors = np.stack([(a - e) / square, (b + d) / square, g * wide / tilt, h * high / tilt], 1)
    slope = np.zeros((len(params), 4, 8))
    slope[:, 0, 0], slope[:, 0, 4] = 1 / profile.shape_ratio, -1 / profile.shape_ratio
    slope[:, 1, 1] = slope[:, 1, 3] = 1 / profile.shape_ratio
    slope[:, 2, 6], slope[:, 3, 7] = wide / profile.tilt_ratio, high / profile.tilt_ratio
    return errors, slope


class Joint:
    """The pulls of one part and its solution."""

    def __init__(
        self, pulls: Sequence[Pull], sizes: Sequence[tuple[float, float]], profile: AnchoringProfile
    ) -> None:
        self.pulls, self.sizes, self.profile = pulls, sizes, profile

    def cost(self, params: Matrix, soft: Sequence[float]) -> float:
        total = float(np.sum(shape(params, self.sizes, self.profile)[0] ** 2))
        for pull, keep in zip(self.pulls, soft, strict=True):
            total += keep * float(np.sum((pull.errors(params)[0] * pull.weight[:, None]) ** 2))
        return total

    def normal(self, params: Matrix, soft: Sequence[float]) -> tuple[Matrix, Matrix]:
        count = params.size
        normal, slope = np.zeros((count, count)), np.zeros(count)
        errors, bent = shape(params, self.sizes, self.profile)
        for k in range(len(params)):
            where = slice(8 * k, 8 * k + 8)
            normal[where, where] += bent[k].T @ bent[k]
            slope[where] += bent[k].T @ errors[k]
        for pull, keep in zip(self.pulls, soft, strict=True):
            error, da, db = pull.errors(params)
            weight = np.repeat(pull.weight, 2) * np.sqrt(keep)
            both = da.reshape(-1, 8)
            at = np.arange(8 * pull.a, 8 * pull.a + 8)
            if db is not None and pull.b is not None:
                both = np.hstack([both, -db.reshape(-1, 8)])
                at = np.r_[at, np.arange(8 * pull.b, 8 * pull.b + 8)]
            both = both * weight[:, None]
            normal[np.ix_(at, at)] += both.T @ both
            slope[at] += both.T @ (error.reshape(-1) * weight)
        return normal, slope

    def solve(self, params: Matrix, soft: Sequence[float]) -> Matrix:
        damping, current = 1e-3, self.cost(params, soft)
        for _ in range(STEPS):
            normal, slope = self.normal(params, soft)
            step = np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-12), -slope)
            trial = params + step.reshape(params.shape)
            cost = self.cost(trial, soft)
            if cost < current:
                done = current - cost < 1e-9 * current
                params, current, damping = trial, cost, damping / 10
                if done:
                    break
            else:
                damping *= 10
                if damping > 1e9:
                    break
        return params

    def robust(self, params: Matrix) -> Matrix:
        """Solved again and again, each time with less weight for the anchors that disagree."""
        soft = [1.0] * len(self.pulls)
        for _ in range(ROUNDS):
            params = self.solve(params, soft)
            now = [1.0 if p.target is None else 1 / (1 + (p.size(params) / SOFT) ** 2)
                   for p in self.pulls]  # fmt: skip
            if max(abs(x - y) for x, y in zip(now, soft, strict=True)) < 1e-3:
                break
            soft = now
        return params


class Frame:
    """The ground in units of a work pixel, south down, around the middle of the anchors."""

    def __init__(self, ground: Matrix, unit: float) -> None:
        self.middle, self.unit = ground.mean(axis=0), unit

    def of(self, ground: Matrix) -> Matrix:
        return (ground - self.middle) * [1, -1] / self.unit

    def back(self) -> Matrix:
        return np.array([[self.unit, 0, self.middle[0]], [0, -self.unit, self.middle[1]],
                         [0, 0, 1.0]])  # fmt: skip
