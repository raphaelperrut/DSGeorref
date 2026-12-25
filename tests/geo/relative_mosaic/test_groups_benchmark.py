"""The EPIC-101 benchmark follows from its own evidence: the overlaps of the real lot of 103
photos give the sets and the groups it records, and the smallest area the search takes is one
the measurement supports."""

import json
from pathlib import Path
from typing import Any

import numpy as np
from dsgeorref_geo.contexts.relative_mosaic.adapters.adjusting import settle
from dsgeorref_geo.contexts.relative_mosaic.adapters.command import read_profile
from dsgeorref_geo.contexts.relative_mosaic.adapters.grouping_command import _centre
from dsgeorref_geo.contexts.relative_mosaic.domain.graph import Edge, components, strong
from dsgeorref_geo.contexts.relative_mosaic.domain.grouping import grouped
from dsgeorref_geo.contexts.relative_mosaic.domain.quality import plausible

ROOT = Path(__file__).resolve().parents[3]
BENCHMARK = ROOT / "infra/benchmarks/mosaics/benchmark-epic-101-grupos.json"
PROFILES = ROOT / "infra/mosaic-profiles"


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_groups_of_the_real_lot_follow_from_its_overlaps() -> None:
    lot = _json(BENCHMARK)["lot"]
    profile, _ = read_profile(PROFILES / "mosaico-relativo-0.2.0.json")
    scale = lot["work_scale"]
    down = np.diag([1 / scale, 1 / scale, 1.0])
    sizes = {p["name"]: (float(p["width"] // scale), float(p["height"] // scale))
             for p in lot["photos"]}  # fmt: skip
    edges = [
        Edge(p["a"], p["b"], p["inliers"],
             down @ np.reshape(p["homography"], (3, 3)) @ np.linalg.inv(down))
        for p in lot["pairs"]
    ]  # fmt: skip
    assert all(plausible(e.homography, sizes[e.a], profile.max_pair_scale_ratio) for e in edges)
    kept = strong(edges, sizes, profile.min_bridge_inliers)
    parts = components(sizes, kept)
    assert [len(p) for p in parts] == [c["photos"] for c in lot["components"]]
    assert sum(map(len, parts)) == len(lot["photos"]) == 103
    found = []
    for part in parts:
        solution = settle(part, kept, sizes, profile.max_edge_residual_px,
                          profile.max_dropped_ratio)  # fmt: skip
        assert solution.quality["passes"] and not solution.dropped
        centres = {n: _centre(m, sizes[n]) for n, m in solution.to_frame.items()}
        found += grouped(part, solution.edges, centres, profile.target_photos,
                         profile.max_photos, profile.shared_photos)  # fmt: skip
    assert [g.photos for g in found] == [sorted(g["photos"]) for g in lot["groups"]]
    assert all(g["verdict"] != "rejected" and g["state"] == "anchorable" for g in lot["groups"])


def test_the_smallest_area_searched_is_one_the_measurement_supports() -> None:
    limit = _json(PROFILES / "verificador-0.1.0.json")["search"]["min_area_km2"]
    rows = _json(BENCHMARK)["minimum"]
    clear = [
        r["area_km2"] for r in rows
        if r["true_sheet"] and r["true_sheet"]["loftr"] >= 2 * max(1, r["best_wrong_loftr"])
        and r["true_sheet"]["disk_lightglue"] > 0
    ]  # fmt: skip
    # LoFTR sweeps the sheets: below the limit it does not tell the right one apart
    assert clear and min(clear) >= 0.98 * limit
