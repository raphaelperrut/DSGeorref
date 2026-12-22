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
