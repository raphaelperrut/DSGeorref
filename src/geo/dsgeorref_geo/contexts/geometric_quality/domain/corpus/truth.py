"""The ground truth of a target, from the Owner's points (EPIC-023 Lote 5, EPIC-022 Lote 4).

`fit_homography` is the least-squares homography through the points (normalised DLT):
it is the floor of every candidate (relief and marking keep it off zero) and the best
available stand-in for where the whole photo truly lies, its footprint and centre.
"""

import numpy as np
from numpy.typing import NDArray

Points = list[tuple[float, float, float, float]]  # target x, y -> easting, northing
Matrix = NDArray[np.float64]


def _normaliser(p: NDArray[np.float64]) -> Matrix:
    c = p.mean(axis=0)
    s = np.sqrt(2) / max(float(np.linalg.norm(p - c, axis=1).mean()), 1e-12)
    return np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]])


def fit_homography(points: Points) -> Matrix:
    src = np.array([(x, y) for x, y, _, _ in points], float)
    dst = np.array([(e, n) for _, _, e, n in points], float)
    ts, td = _normaliser(src), _normaliser(dst)
    a = (np.c_[src, np.ones(len(src))] @ ts.T)[:, :2]
    b = (np.c_[dst, np.ones(len(dst))] @ td.T)[:, :2]
    rows = []
    for (x, y), (u, v) in zip(a, b, strict=True):
        rows += [[-x, -y, -1, 0, 0, 0, u * x, u * y, u], [0, 0, 0, -x, -y, -1, v * x, v * y, v]]
    h = np.linalg.svd(np.array(rows))[2][-1].reshape(3, 3)
    h = np.linalg.inv(td) @ h @ ts
    # The SVD fixes h only up to scale, sign included: normalise h33 = 1, as the candidate
    # contract does, so that w > 0 keeps meaning "before the horizon".
    return np.asarray(h / h[2, 2], np.float64)


def project(h: Matrix, points: NDArray[np.float64]) -> NDArray[np.float64]:
    mapped = np.c_[points, np.ones(len(points))] @ h.T
    return np.asarray(mapped[:, :2] / mapped[:, 2:], np.float64)


def floor_rmse(points: Points) -> float:
    """RMSE of the least-squares homography through the points themselves."""
    src = np.array([(x, y) for x, y, _, _ in points], float)
    dst = np.array([(e, n) for _, _, e, n in points], float)
    error = project(fit_homography(points), src) - dst
    return round(float(np.sqrt(np.mean(np.sum(error**2, axis=1)))), 1)
