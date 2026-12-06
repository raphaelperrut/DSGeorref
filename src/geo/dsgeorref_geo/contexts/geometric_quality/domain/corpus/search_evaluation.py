"""Probable search against the corpus ground truth (EPIC-022 Lote 4, ADR-053).

A development benchmark, not a verdict. For each target, the true footprint is the photo
outline projected by the homography fitted through the Owner's points (truth.py), and
its true centre is the projected image centre. It measures:
- `hit_rank`: the rank of the first window that contains the true centre (None: none);
- `hit_coverage`: the share of the true footprint inside that window, and `first_coverage`
  the same for the window ranked first;
- `localization_error_m`: distance from the coarse centre to the true centre, when the
  coarse localization was kept.
Per split: targets, recall within 1 and within 3 windows and within all windows returned,
coarse localizations kept, median localization error and median coverage at the hit.
Windows are read through the published reference-candidate-set contract, never BC-005 types.
"""

import math
from collections.abc import Mapping
from statistics import median
from typing import Any

import numpy as np

from .gcp import GcpFile
from .records import Manifest
from .report import target_splits
from .truth import fit_homography, project

Box = tuple[float, float, float, float]


def _cut(
    points: list[tuple[float, float]], axis: int, value: float, keep_above: bool
) -> list[tuple[float, float]]:
    """One Sutherland-Hodgman step: keep the side of the line coord[axis] = value."""

    def inside(p: tuple[float, float]) -> bool:
        return p[axis] >= value if keep_above else p[axis] <= value

    def cross(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
        t = (value - a[axis]) / (b[axis] - a[axis])
        point = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        return (value, point[1]) if axis == 0 else (point[0], value)

    out: list[tuple[float, float]] = []
    for i, current in enumerate(points):
        previous = points[i - 1]
        if inside(current):
            if not inside(previous):
                out.append(cross(previous, current))
            out.append(current)
        elif inside(previous):
            out.append(cross(previous, current))
    return out


def _clip(polygon: list[tuple[float, float]], box: Box) -> list[tuple[float, float]]:
    """The part of a convex polygon inside an axis-aligned box."""
    x0, y0, x1, y1 = box
    for axis, value, above in ((0, x0, True), (0, x1, False), (1, y0, True), (1, y1, False)):
        polygon = _cut(polygon, axis, value, above) if polygon else polygon
    return polygon


def _area(polygon: list[tuple[float, float]]) -> float:
    if len(polygon) < 3:
        return 0.0
    pairs = zip(polygon, polygon[1:] + polygon[:1], strict=True)
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in pairs)) / 2


def _coverage(footprint: list[tuple[float, float]], box: Box) -> float:
    return round(_area(_clip(footprint, box)) / _area(footprint), 3)


def _inside(point: tuple[float, float], box: Box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def _target(result: Mapping[str, Any], size: tuple[int, int], gcp: GcpFile) -> dict[str, Any]:
    h = fit_homography([(x, y, e, n) for _, x, y, e, n in gcp.points])
    w, hgt = size
    corners = project(h, np.array([[0, 0], [w, 0], [w, hgt], [0, hgt]], float))
    footprint = [(float(x), float(y)) for x, y in corners]
    cx, cy = project(h, np.array([[w / 2, hgt / 2]], float))[0]
    centre = (float(cx), float(cy))
    windows = [(c["rank"], tuple(c["bounds"]), c["source"]) for c in result["candidates"]]
    hit = next(((r, b, s) for r, b, s in windows if _inside(centre, b)), None)
    loc = result.get("localization")
    return {
        "target_id": result["target_id"],
        "status": result["status"],
        "windows": len(windows),
        "first_source": windows[0][2] if windows else None,
        "hit_rank": None if hit is None else hit[0],
        "hit_source": None if hit is None else hit[2],
        "hit_coverage": None if hit is None else _coverage(footprint, hit[1]),
        "first_coverage": _coverage(footprint, windows[0][1]) if windows else None,
        "localization_inliers": None if loc is None else loc["inliers"],
        "localization_error_m": None if loc is None else round(math.dist(loc["center"], centre)),
        "localization_note": result.get("localization_note"),
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ranks = [r["hit_rank"] for r in rows]
    errors = [r["localization_error_m"] for r in rows if r["localization_error_m"] is not None]
    hits = [r["hit_coverage"] for r in rows if r["hit_coverage"] is not None]
    return {
        "targets": len(rows),
        "hit_within_1": sum(k is not None and k <= 1 for k in ranks),
        "hit_within_3": sum(k is not None and k <= 3 for k in ranks),
        "hit_any": sum(k is not None for k in ranks),
        "coarse_kept": len(errors),
        "median_localization_error_m": round(median(errors)) if errors else None,
        "median_hit_coverage": round(median(hits), 3) if hits else None,
    }


def evaluate_search(
    manifest: Manifest,
    results: Mapping[str, Mapping[str, Any]],
    sizes: Mapping[str, tuple[int, int]],
    gcps: Mapping[str, GcpFile],
) -> dict[str, Any]:
    """`results`, `sizes` and `gcps` by target asset id (one ground truth per target)."""
    split_of = target_splits(manifest)
    rows = [_target(results[t], sizes[t], gcps[t]) for t in results if t in gcps and t in sizes]
    splits = {}
    for split in manifest.splits:
        mine = [r for r in rows if split_of.get(r["target_id"]) == split.name]
        if mine:
            splits[split.name] = _summary(mine)
    return {
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "splits": splits,
        "targets": rows,
    }
