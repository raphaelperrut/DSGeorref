"""Pairwise evidence and the global alignment (EPIC-098, ADR-073, REQ-MOS-003).

`photos(paths, profile)` reads each photo once, in grey, at 1/work_scale (area average),
with the frame margin masked, and finds its SIFT features (CLAHE first). `pairs` matches every
pair of photos (Lowe's ratio, USAC_MAGSAC) and keeps the overlaps with enough inliers.
`align` starts from the maximum spanning tree of a component and then solves every photo's
homography to the root's frame against all its overlaps at once, block by block: each photo
in turn is refitted (least squares, no RANSAC: the inliers are already the evidence) to
where its neighbours put a grid of its points, the root held fixed, until nothing moves.
"""

import hashlib
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
from numpy.typing import NDArray

from ..domain.graph import Edge, Matrix, spanning_tree
from ..domain.profile import MosaicProfile
from ..domain.quality import grid

ROUNDS = 50
STILL_PX = 1e-3


@dataclass(frozen=True)
class Photo:
    name: str
    path: Path
    sha256: str
    size: tuple[int, int]  # full-resolution width, height
    work: tuple[int, int]  # work width, height
    points: NDArray[np.float32]
    descriptors: NDArray[np.float32]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_photo(path: Path, profile: MosaicProfile) -> Photo:
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"foto ilegível: {path.name}")
    height, width = image.shape
    scale = profile.work_scale
    small = cv2.resize(image, (width // scale, height // scale), interpolation=cv2.INTER_AREA)
    h, w = small.shape
    margin = int(profile.frame_margin_ratio * min(h, w))
    mask = np.zeros_like(small)
    mask[margin : h - margin, margin : w - margin] = 255
    sift = cv2.SIFT.create(nfeatures=profile.features)
    keypoints, descriptors = sift.detectAndCompute(cv2.createCLAHE(2.0, (8, 8)).apply(small), mask)
    points = np.asarray([k.pt for k in keypoints], np.float32).reshape(-1, 2)
    found = cast(Any, descriptors)
    vectors = np.zeros((0, 128), np.float32) if found is None else np.asarray(found, np.float32)
    return Photo(path.stem, path, _sha256(path), (width, height), (w, h), points, vectors)


def pair(first: Photo, second: Photo, profile: MosaicProfile) -> Edge | None:
    if len(first.descriptors) < 8 or len(second.descriptors) < 8:
        return None
    matches = cv2.BFMatcher(cv2.NORM_L2).knnMatch(first.descriptors, second.descriptors, k=2)
    good = [m[0] for m in matches if len(m) == 2 and m[0].distance < profile.ratio * m[1].distance]
    if len(good) < profile.min_pair_inliers:
        return None
    src = first.points[[g.queryIdx for g in good]]
    dst = second.points[[g.trainIdx for g in good]]
    matrix, inliers = cv2.findHomography(
        src, dst, cv2.USAC_MAGSAC, profile.ransac_px, maxIters=10_000, confidence=0.999
    )
    count = int(inliers.sum()) if inliers is not None else 0
    if matrix is None or count < profile.min_pair_inliers:
        return None
    return Edge(first.name, second.name, count, np.asarray(matrix, np.float64))


def pairs(photos: Sequence[Photo], profile: MosaicProfile) -> list[Edge]:
    found = (pair(a, b, profile) for a, b in itertools.combinations(photos, 2))
    return [e for e in found if e is not None]


def _targets(
    name: str, edges: Sequence[Edge], to_frame: Mapping[str, Matrix], size: tuple[float, float]
) -> tuple[Matrix, Matrix]:
    """Grid points of `name` and where its neighbours put them in the frame."""
    points = grid(size)
    sources, targets = [], []
    for edge in edges:
        if name not in (edge.a, edge.b):
            continue
        other = edge.b if edge.a == name else edge.a
        step = edge.homography if edge.a == name else np.linalg.inv(edge.homography)
        moved = to_frame[other] @ step @ points
        weight = int(np.ceil(np.sqrt(edge.inliers) / 4))
        sources += [points[:2].T] * weight
        targets += [(moved[:2] / moved[2]).T] * weight
    return np.vstack(sources), np.vstack(targets)


def align(
    part: Sequence[str], edges: Sequence[Edge], sizes: Mapping[str, tuple[float, float]]
) -> tuple[str, dict[str, Matrix]]:
    """The root and every photo's work pixels -> the root's work pixels."""
    inside = [e for e in edges if e.a in part and e.b in part]
    root, to_frame = spanning_tree(part, inside)
    for _ in range(ROUNDS):
        moved = 0.0
        for name in sorted(part):
            if name == root:
                continue
            src, dst = _targets(name, inside, to_frame, sizes[name])
            fitted = cast(Any, cv2.findHomography(src, dst, 0)[0])
            if fitted is None:  # degenerate targets: keep the tree's answer
                continue
            matrix = np.asarray(fitted, np.float64)
            corners = grid(sizes[name])
            before = to_frame[name] @ corners
            after = matrix @ corners
            moved = max(
                moved, float(np.max(np.hypot(*(before[:2] / before[2] - after[:2] / after[2]))))
            )
            to_frame[name] = matrix / matrix[2, 2]
        if moved < STILL_PX:
            break
    return root, _refine(root, sorted(part), inside, sizes, to_frame)


def _residuals(
    params: Matrix,
    names: Sequence[str],
    root: str,
    edges: Sequence[Edge],
    grids: Mapping[str, Matrix],
) -> Matrix:
    frame = {root: np.eye(3)}
    for k, name in enumerate(n for n in names if n != root):
        frame[name] = np.append(params[8 * k : 8 * k + 8], 1.0).reshape(3, 3)
    out = []
    for edge in edges:
        points = grids[edge.a]
        direct = frame[edge.a] @ points
        through = frame[edge.b] @ edge.homography @ points
        diff = direct[:2] / direct[2] - through[:2] / through[2]
        out.append(diff.ravel() * np.sqrt(edge.inliers) / 10)
    return np.concatenate(out)


def _refine(
    root: str,
    names: Sequence[str],
    edges: Sequence[Edge],
    sizes: Mapping[str, tuple[float, float]],
    to_frame: dict[str, Matrix],
) -> dict[str, Matrix]:
    """Levenberg-Marquardt on every overlap at once (numeric Jacobian), from the block
    solution: the least squares of all the pairwise evidence."""
    free = [n for n in names if n != root]
    if not free or not edges:
        return to_frame
    grids = {n: grid(sizes[n]) for n in names}
    params = np.concatenate([(to_frame[n] / to_frame[n][2, 2]).ravel()[:8] for n in free])
    damping = 1e-3
    current = _residuals(params, names, root, edges, grids)
    for _ in range(30):
        step_size = np.maximum(np.abs(params) * 1e-7, 1e-9)
        jacobian = np.empty((current.size, params.size))
        for i in range(params.size):
            moved = params.copy()
            moved[i] += step_size[i]
            jacobian[:, i] = (_residuals(moved, names, root, edges, grids) - current) / step_size[i]
        normal = jacobian.T @ jacobian
        gradient = jacobian.T @ current
        delta = np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-12), -gradient)
        trial = _residuals(params + delta, names, root, edges, grids)
        if trial @ trial < current @ current:
            params, current, damping = params + delta, trial, damping / 10
        else:
            damping *= 10
        if np.linalg.norm(delta) < 1e-10 * (np.linalg.norm(params) + 1e-12):
            break
    return {root: np.eye(3)} | {
        n: np.append(params[8 * k : 8 * k + 8], 1.0).reshape(3, 3) for k, n in enumerate(free)
    }
