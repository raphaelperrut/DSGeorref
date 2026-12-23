"""EPIC-098 Lote 3c: the blind national triage of the 14 Piracanjuba photos, as recorded.

The benchmark keeps the Owner's report as written; this test checks that it follows the
contract, that the true sheets exist in the packaged MI grid and that the recorded result
is what the report says.
"""

import hashlib
import json
from pathlib import Path

import jsonschema
from dsgeorref_geo.contexts.reference_discovery.adapters.triage import SHEETS, read_sheets

ROOT = Path(__file__).resolve().parents[4]
BENCHMARK = ROOT / "infra/benchmarks/triage/benchmark-epic-098-triagem.json"
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/triagem-nacional"
SCHEMA = CONTRACT / "reference-triage.schema.json"
PROFILE = ROOT / "infra/triage-profiles/triagem-nacional-0.1.0.json"


def test_the_blind_triage_benchmark_follows_from_its_report() -> None:
    bench = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    report = bench["report"]
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(report, schema)
    assert bench["run"]["profile"] == report["profile"] == "triagem-nacional-0.1.0"
    assert bench["run"]["profile_sha256"] == hashlib.sha256(PROFILE.read_bytes()).hexdigest()
    grid = read_sheets(SHEETS)
    sheets = grid.values() if isinstance(grid, dict) else grid
    by_mi = {s["mi"]: s["inom"] for s in sheets}
    assert all(by_mi[t["mi"]] == t["inom"] for t in bench["truth"])
    result = bench["result"]
    assert result["sheets_seen"] == report["sheets"] == len(by_mi)
    assert result["max_coarse_inliers"] == max(r["inliers"] for r in report["coarse_top"])
    assert result["kept_after_coarse"] == report["kept_after_coarse"]
    assert result["candidates"] == len(report["candidates"]) == 0
    shown = {c["mi"] for c in report["candidates"]}
    assert result["truth_found"] == any(t["mi"] in shown for t in bench["truth"])


def test_the_order_of_the_matchers_follows_from_the_measurement() -> None:
    """EPIC-112 Lote 2 (ADR-074 D3): the profile's order is the one measured, the true sheet
    comes first, and the second matcher is what separates it from the others."""
    bench = json.loads((BENCHMARK.parent / "benchmark-epic-112-triagem.json").read_text("utf-8"))
    report, alone = bench["report"], bench["alone"]
    schema = json.loads((CONTRACT / "matcher-triage.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(report, schema)
    path = ROOT / "infra/triage-profiles/triagem-nacional-0.2.0.json"
    assert bench["run"]["profile_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    declared = [m["matcher_id"] for m in json.loads(path.read_text("utf-8"))["matchers"]]
    assert [m["matcher_id"] for m in report["matchers"]] == declared == ["loftr", "disk-lightglue"]
    assert report["complete"] and report["truth"]["candidates"]["2336"] == 1
    assert alone["loftr"]["true_sheet_inliers"] > 3 * alone["loftr"]["best_wrong_inliers"]
    assert alone["disk-lightglue"]["true_sheet_inliers"] == 0
    best, *others = report["candidates"]
    assert all(best["inliers"] > 20 * c["inliers"] for c in others)


def test_the_whole_country_is_searched_and_the_true_sheet_stands_out() -> None:
    """EPIC-112 Lote 3: the blind search the SIFT could not make. The recorded result follows
    the contract, and the positions follow from it by the product's own rule."""
    from dsgeorref_geo.contexts.relative_mosaic.domain import placing

    bench = json.loads((BENCHMARK.parent / "benchmark-epic-112-nacional.json").read_text("utf-8"))
    report, positions = bench["report"], bench["positions"]
    schema = json.loads((CONTRACT / "matcher-triage.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(report, schema)
    path = ROOT / "infra/triage-profiles/triagem-nacional-0.2.0.json"
    assert bench["run"]["profile_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["complete"] and report["sheets"] == 3055
    best, second = report["candidates"][:2]
    assert best["mi"] == bench["truth"][0]["mi"] == positions["document"]["sheet"]["mi"]
    assert best["inliers"] > 20 * second["inliers"]
    assert placing.clear(report["candidates"], placing.MIN_LEAD) is None
    errors = positions["error_m"]
    assert set(errors) == {p["name"] for p in positions["document"]["photos"]}
    assert max(errors.values()) < 11_000 - 7_200  # half the lot's window minus half a photo
