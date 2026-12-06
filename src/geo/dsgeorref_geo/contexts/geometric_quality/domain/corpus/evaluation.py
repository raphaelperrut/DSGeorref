"""Homography candidates against the corpus ground truth (EPIC-023 Lote 5, ADR-053).

A development benchmark, not a verdict: accepting or rejecting is the SGV's (EPIC-024)
and the promotion gate's (Lote 4 of EPIC-021). For every positive pair it measures the
candidate on the Owner's points (target pixel -> map, both in the contract spaces):
RMSE, median and maximum error in metres, and the floor, the RMSE of the best
homography through the points themselves (relief and marking make it non-zero; the spike
found 38 m on AST-10). For every negative it records what the estimator produced, which
the SGV will have to reject. Candidates are read through their published contract
(homography-candidate), never through BC-006 types. With the SGV verdicts (EPIC-024
Lote 4), each row also carries the verdict and failure class, and each summary counts
what the SGV accepted and sent to review among positives and negatives.
"""

import math
from collections.abc import Mapping
from statistics import median
from typing import Any

from .gcp import GcpFile
from .records import Manifest, Pair
from .report import target_splits
from .truth import Points, floor_rmse


def _project(rows: list[list[float]], x: float, y: float) -> tuple[float, float] | None:
    w = rows[2][0] * x + rows[2][1] * y + rows[2][2]
    if not w > 0:
        return None
    return (
        (rows[0][0] * x + rows[0][1] * y + rows[0][2]) / w,
        (rows[1][0] * x + rows[1][1] * y + rows[1][2]) / w,
    )


def _errors(rows: list[list[float]], points: Points) -> dict[str, Any]:
    errors = []
    for x, y, east, north in points:
        mapped = _project(rows, x, y)
        errors.append(
            math.inf if mapped is None else math.hypot(mapped[0] - east, mapped[1] - north)
        )
    finite = all(math.isfinite(e) for e in errors)
    return {
        "points": len(points),
        "rmse_m": round(math.sqrt(sum(e * e for e in errors) / len(errors)), 1) if finite else None,
        "median_m": round(median(errors), 1) if finite else None,
        "max_m": round(max(errors), 1) if finite else None,
        "beyond_horizon": not finite,
    }


Decision = tuple[str, str | None]  # SGV verdict, failure class


def _pair(
    pair: Pair,
    candidate: Mapping[str, Any] | None,
    gcp: GcpFile | None,
    decision: Decision | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {"pair_id": pair.pair_id, "kind": pair.kind, "strata": dict(pair.strata)}
    if pair.negative_class:
        row["negative_class"] = pair.negative_class
    if decision is not None:
        row |= {"verdict": decision[0], "failure_class": decision[1]}
    if candidate is None:
        return {**row, "status": "missing"}
    failure = candidate.get("failure")
    row |= {
        "status": candidate["status"],
        "failure": None if failure is None else failure["code"],
        "inliers": candidate["correspondences"]["inliers"],
    }
    if pair.kind == "positive" and gcp is not None:
        points = [(x, y, e, n) for _, x, y, e, n in gcp.points]
        row["floor_rmse_m"] = floor_rmse(points)
        if candidate["status"] == "estimated":
            row |= _errors(candidate["homography"], points)
    return row


def _decided(
    rows: list[dict[str, Any]], positives: list[dict[str, Any]], negatives: list[dict[str, Any]]
) -> dict[str, int]:
    """What the SGV accepted or sent to review, when the rows carry verdicts."""
    if not any("verdict" in r for r in rows):
        return {}
    return {
        f"{name}_{verdict}": sum(r.get("verdict") == verdict for r in group)
        for name, group in (("positives", positives), ("negatives", negatives))
        for verdict in ("accepted", "reviewable")
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    positives = [r for r in rows if r["kind"] == "positive"]
    measured = [r["rmse_m"] for r in positives if r.get("rmse_m") is not None]
    negatives = [r for r in rows if r["kind"] == "negative"]
    decided = _decided(rows, positives, negatives)
    return {
        "positives": len(positives),
        "positives_estimated": sum(r["status"] == "estimated" for r in positives),
        "median_rmse_m": round(median(measured), 1) if measured else None,
        "median_floor_rmse_m": round(
            median(r["floor_rmse_m"] for r in positives if "floor_rmse_m" in r), 1
        )
        if any("floor_rmse_m" in r for r in positives)
        else None,
        "negatives": len(negatives),
        "negatives_estimated": sum(r["status"] == "estimated" for r in negatives),
        "missing": sum(r["status"] == "missing" for r in rows),
        **decided,
    }


def evaluate(
    manifest: Manifest,
    candidates: Mapping[str, Mapping[str, Any]],
    gcps: Mapping[str, GcpFile],
    pair_ids: list[str] | None = None,
    decisions: Mapping[str, Decision] | None = None,
) -> dict[str, Any]:
    """Per pair and per split, for the pairs in `pair_ids` (default: every pair)."""
    split_of = target_splits(manifest)
    chosen = [p for p in manifest.pairs if pair_ids is None or p.pair_id in pair_ids]
    decided = decisions or {}
    rows = [
        _pair(p, candidates.get(p.pair_id), gcps.get(p.gcp_set_id or ""), decided.get(p.pair_id))
        for p in chosen
    ]
    splits = {}
    for split in manifest.splits:
        mine = [
            r
            for r, p in zip(rows, chosen, strict=True)
            if split_of.get(p.target_asset_id) == split.name
        ]
        if mine:
            strata: dict[str, Any] = {}
            for key in manifest.strata:
                for value in sorted({str(r["strata"][key]) for r in mine if key in r["strata"]}):
                    strata[f"{key}={value}"] = _summary(
                        [r for r in mine if str(r["strata"].get(key)) == value]
                    )
            splits[split.name] = {"summary": _summary(mine), "strata": strata}
    return {
        "corpus_id": manifest.corpus_id,
        "corpus_digest": manifest.digest,
        "splits": splits,
        "pairs": rows,
    }
