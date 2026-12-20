"""EPIC-059 (#421): the AST-10 benchmark of the scene search follows from what it records.

The Owner's final run of 19/12/2026 (epic-059-final): the photos the lot left without a
result, through the cascade of sources (Landsat TM, SPOT, Landsat MSS; ADR-068 D16, D17),
with the mosaic of scenes (D20), the conditional bridge (D21) and the orthophoto of a
reviewable homography (ADR-062 D22). The cascades are read again by their own reader (the
choice is made again), and the summary is recomputed from the chosen attempts."""

import json
from pathlib import Path
from statistics import median
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain.scenes import cascade as cs

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
BENCHMARK = ROOT / "infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-059-busca.json"


def _summary(part: dict[str, Any]) -> dict[str, Any]:
    rows = {r["pair_id"]: r for x in part["rounds"] for r in x["pairs"]}
    photos, kept = {}, []
    for photo in part["cascade"]["photos"]:
        chosen = photo["chosen"]
        row = rows.get(chosen["pair_id"]) if chosen else None
        product = None if row is None else row["product"]["product"]
        usable = row is not None and (chosen["verdict"] == "accepted" or product == "orthophoto")
        photos[photo["photo_id"]] = {
            "source_id": chosen and chosen["source_id"], "verdict": chosen and chosen["verdict"],
            "homography_rmse_m": row and row["rmse_m"], "product": product,
            "product_rmse_m": row and row["product_rmse_m"], "usable": usable,
        }  # fmt: skip
        if usable:
            kept.append(row["product_rmse_m"])
    return {"photos": photos, "usable_before": 0, "usable_after": len(kept),
            "median_product_rmse_m": round(median(kept), 2) if kept else None}  # fmt: skip


def test_the_ast10_scene_search_benchmark_follows_from_its_cascades() -> None:
    document = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    for name, part in document["partitions"].items():
        assert cs.parse_cascade(part["cascade"]) == part["cascade"], name
        assert _summary(part) == document["summary"][name], name
        for entry in part["rounds"]:
            for row in entry["pairs"]:
                reason = row["product"]["reason"]
                if row["verdict"] == "rejected":  # D22: never a product
                    assert row["product"]["product"] == "homography", row
                if reason == "orthophoto_reviewable":
                    assert row["verdict"] == "reviewable" and row["camera_plausible"], row
    development, validation = document["summary"].values()
    # every photo the lot had left without a result has a product now
    assert development["usable_after"] == 1 and validation["usable_after"] == 3
    assert development["median_product_rmse_m"] < 40 and validation["median_product_rmse_m"] < 25
