"""The orthophoto against the corpus ground truth (EPIC-111 Lote 5, ADR-062, REQ-ORT-003).

`ops georef-evaluate ... --project FILE [--poses DIR]` adds, for every positive pair with an
estimated candidate and ground truth, what the camera of `ops camera-fit` gives: each point
of the photo goes down its ray to the terrain model of the project, and the error is the
distance to the Owner's point (RMSE, median, maximum, in metres), next to the homography's.
The rule of the project then names the product of the pair (with the SGV verdict when
`--verdicts` is given: no orthophoto from a homography the SGV did not accept) and the error
of the chosen one. Each split's summary gets `ortho`: how many pairs have a plausible pose,
the median RMSE of the homography, of the camera and of the product the rule chose, how
many pairs the camera does better and how many get the orthophoto.
A benchmark for development, not a verdict; the SGV is untouched.
"""

import math
from collections.abc import Mapping
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np

from dsgeorref_geo.contexts.georeferencing.adapters.camera.choosing import ProductChooser
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.elevation import MirrorRefused

from ...domain.corpus.gcp import GcpFile
from ...domain.corpus.records import Manifest
from ...domain.corpus.report import target_splits

MARGIN_M = 1000.0


def _errors(
    found: tuple[Any, Any], points: list[tuple[float, float, float, float]]
) -> dict[str, Any]:
    east, north = found
    truth = np.asarray(points, float)
    errors = np.hypot(east - truth[:, 2], north - truth[:, 3])
    if not np.isfinite(errors).all():
        return {"points": len(points), "rmse_m": None, "median_m": None, "max_m": None}
    return {
        "points": len(points),
        "rmse_m": round(float(np.sqrt(np.mean(errors**2))), 1),
        "median_m": round(float(np.median(errors)), 1),
        "max_m": round(float(errors.max()), 1),
    }


def _camera(chooser: ProductChooser, pose: Any, gcp: GcpFile) -> dict[str, Any]:
    points = [(x, y, e, n) for _, x, y, e, n in gcp.points]
    truth = np.asarray(points, float)
    box = (
        truth[:, 2].min() - MARGIN_M,
        truth[:, 3].min() - MARGIN_M,
        truth[:, 2].max() + MARGIN_M,
        truth[:, 3].max() + MARGIN_M,
    )
    window = chooser.reader.window(box, gcp.crs)
    start = float(np.nanmedian(window.values))
    found = pose.to_ground(truth[:, 0], truth[:, 1], window.sample, iterations=30, start_m=start)
    return _errors(found, points)


def _row(
    row: dict[str, Any],
    gcp: GcpFile,
    folders: tuple[Path, Path | None],
    chooser: ProductChooser,
    verdict: str,
) -> None:
    pair_id = row["pair_id"]
    accepted = verdict == "accepted"
    product = chooser.choose(folders[0], pair_id, folders[1], accepted, verdict == "reviewable")
    found = chooser.pose(folders[0], pair_id, folders[1])
    pose = None if found is None else found[1]
    row["camera"] = None if pose is None else _camera(chooser, pose, gcp)
    row["camera_plausible"] = bool(found and found[0]["plausible"])
    row["product"] = {"product": product.product, "reason": product.reason}
    chosen = row["camera"] if product.product == "orthophoto" else row
    row["product_rmse_m"] = None if chosen is None else chosen.get("rmse_m")


def _median(values: list[Any]) -> float | None:
    finite = [v for v in values if v is not None and math.isfinite(v)]
    return round(median(finite), 1) if finite else None


def ortho_summary(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    measured = [r for r in rows if "product" in r]
    both = [
        r
        for r in measured
        if r.get("rmse_m") is not None and (r["camera"] or {}).get("rmse_m") is not None
    ]
    return {
        "pairs": len(measured),
        "plausible": sum(r["camera_plausible"] for r in measured),
        "median_rmse_m": {
            "homography": _median([r.get("rmse_m") for r in measured]),
            "camera": _median([(r["camera"] or {}).get("rmse_m") for r in measured]),
            "chosen_by_rule": _median([r["product_rmse_m"] for r in measured]),
        },
        "camera_better": sum(r["camera"]["rmse_m"] < r["rmse_m"] for r in both),
        "orthophoto_by_rule": sum(r["product"]["product"] == "orthophoto" for r in measured),
    }


def add_ortho(
    report: dict[str, Any],
    manifest: Manifest,
    gcps: Mapping[str, GcpFile],
    folders: tuple[Path, Path | None],
    chooser: ProductChooser,
) -> list[str]:
    """Adds the camera's rows and summaries to an evaluation report; the problems."""
    pairs = {p.pair_id: p for p in manifest.pairs}
    problems = []
    for row in report["pairs"]:
        pair = pairs[row["pair_id"]]
        gcp = gcps.get(pair.gcp_set_id or "")
        if pair.kind != "positive" or gcp is None or row.get("status") != "estimated":
            continue
        try:
            _row(row, gcp, folders, chooser, str(row.get("verdict", "accepted")))
        except (OSError, ValueError, KeyError, MirrorRefused) as error:
            problems.append(f"{row['pair_id']}: câmera: {error}")
    split_of = target_splits(manifest)
    for name, split in report["splits"].items():
        mine = [
            r for r in report["pairs"] if split_of.get(pairs[r["pair_id"]].target_asset_id) == name
        ]
        split["summary"]["ortho"] = ortho_summary(mine)
    return problems
