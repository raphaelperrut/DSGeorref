"""EPIC-093 Lote 3 (ADR-072 D6): the working-CRS benchmark.

Areas across Brazil (zone borders, both sides of the Equator, the far west and the islands,
a 600 km strip) and the AST-10 sheet, each with its selection under the official profile; and,
for the AST-10, how far the old choice (WGS 84 / UTM 23S, EPSG:32723) and the new one (SIRGAS
2000 / UTM 23S, EPSG:31983) put the same ground point. The benchmark is exactly what this
module derives."""

import json
from pathlib import Path
from typing import Any

import numpy as np
from dsgeorref_geo.contexts.reference_discovery.adapters import crs_selection as cs
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[4]
BENCHMARK = ROOT / "infra/benchmarks/crs/benchmark-epic-093-crs.json"
PROFILE_PATH = ROOT / "infra/crs-profiles/crs-de-trabalho-0.1.0.json"
AREAS = {
    "ast10-mi1991": {"west": -46.5, "south": -16.0, "east": -46.0, "north": -15.5},
    "divisa-23-24": {"west": -42.3, "south": -10.2, "east": -41.7, "north": -9.8},
    "equador-22": {"west": -48.4, "south": -0.3, "east": -47.6, "north": 0.3},
    "belem": {"west": -48.6, "south": -1.6, "east": -48.3, "north": -1.3},
    "boa-vista": {"west": -60.8, "south": 2.7, "east": -60.6, "north": 2.9},
    "acre-18": {"west": -72.5, "south": -9.5, "east": -72.0, "north": -9.0},
    "noronha": {"west": -32.5, "south": -3.9, "east": -32.3, "north": -3.8},
    "chui": {"west": -53.5, "south": -33.8, "east": -53.3, "north": -33.6},
    "faixa-600-km": {"west": -50.0, "south": -20.0, "east": -44.0, "north": -19.0},
}


def _shift(area: dict[str, float]) -> float:
    """Largest distance, metres, between EPSG:32723 and EPSG:31983 coordinates of the
    area's corners and centre."""
    lon = np.array([area["west"], area["east"], area["east"], area["west"],
                    (area["west"] + area["east"]) / 2])  # fmt: skip
    lat = np.array([area["south"], area["south"], area["north"], area["north"],
                    (area["south"] + area["north"]) / 2])  # fmt: skip
    old = Transformer.from_crs("EPSG:4674", "EPSG:32723", always_xy=True).transform(lon, lat)
    new = Transformer.from_crs("EPSG:4674", "EPSG:31983", always_xy=True).transform(lon, lat)
    return float(np.max(np.hypot(old[0] - new[0], old[1] - new[1])))


def build() -> dict[str, Any]:
    profile = cs.load_profile(PROFILE_PATH)
    rows = {}
    for name, area in AREAS.items():
        found = cs.select_working(area, profile)
        rows[name] = {
            "state": found["state"],
            "crs": found["working"] and found["working"]["crs"],
            "max_distortion_ppm": found["working"]
            and round(found["working"]["max_distortion_ppm"]),
            "candidates": len(found["candidates"]),
            "reason": found["reason"],
        }
    return {
        "schema_version": "1.0.0",
        "benchmark": "epic-093-crs",
        "epic": "EPIC-093",
        "issue": 510,
        "profile": str(PROFILE_PATH.relative_to(ROOT)),
        "areas": rows,
        "ast10_wgs84_to_sirgas_m": round(_shift(AREAS["ast10-mi1991"]), 3),
    }


def test_the_crs_benchmark_follows_from_the_selection() -> None:
    found = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    assert build() == found
    assert found["areas"]["ast10-mi1991"]["crs"] == "EPSG:31983"
    assert found["areas"]["faixa-600-km"]["state"] == "refused"
    selected = [r for r in found["areas"].values() if r["state"] == "selected"]
    assert len(selected) == len(AREAS) - 1
    assert all(r["max_distortion_ppm"] <= 2500 for r in selected)
    # SIRGAS 2000 and WGS 84 coincide in pyproj (null transformation): nothing moves
    assert found["ast10_wgs84_to_sirgas_m"] < 1.0
