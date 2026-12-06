"""EPIC-023 Lote 5: the evaluation domain (floor, errors, horizon, failures)."""

import json
from pathlib import Path

import numpy as np
from dsgeorref_geo.contexts.geometric_quality.domain import corpus
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.evaluation import evaluate
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.gcp import GcpFile
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.truth import floor_rmse

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
EXAMPLE = ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
MANIFEST = corpus.parse(
    json.loads((EXAMPLE / "examples/corpus-manifest.example.json").read_text("utf-8"))
)
H = [[2.5, 0.1, 200000.0], [0.08, -2.5, 8500000.0], [1e-6, 2e-6, 1.0]]


def _map(x: float, y: float) -> tuple[float, float]:
    w = H[2][0] * x + H[2][1] * y + H[2][2]
    return (H[0][0] * x + H[0][1] * y + H[0][2]) / w, (H[1][0] * x + H[1][1] * y + H[1][2]) / w


def _gcp(noise: float = 0.0) -> GcpFile:
    rng = np.random.default_rng(1)
    grid = [(x, y) for x in (100.0, 1500.0, 3000.0, 4500.0) for y in (200.0, 2600.0, 5000.0)]
    points = tuple(
        (i, x, y, *(np.array(_map(x, y)) + rng.normal(0, noise, 2)))
        for i, (x, y) in enumerate(grid)
    )
    return GcpFile(
        "faixa-a-gabarito-1",
        "faixa-a-alvo-1",
        "a" * 64,
        5400,
        5280,
        "faixa-a-ref-1",
        "b" * 64,
        "EPSG:32723",
        points,
    )


def _candidate(rows, status="estimated", failure=None) -> dict:
    return {
        "status": status,
        "homography": rows,
        "failure": failure,
        "correspondences": {"inliers": 50},
    }


def test_floor_is_zero_on_an_exact_homography_and_grows_with_relief() -> None:
    exact = [(x, y, e, n) for _, x, y, e, n in _gcp().points]
    noisy = [(x, y, e, n) for _, x, y, e, n in _gcp(30.0).points]
    assert floor_rmse(exact) < 0.01
    assert 10 < floor_rmse(noisy) < 40


def _row(candidate) -> dict:
    report = evaluate(
        MANIFEST, {"faixa-a-par-1": candidate}, {"faixa-a-gabarito-1": _gcp()}, ["faixa-a-par-1"]
    )
    return report["pairs"][0]


def test_errors_are_measured_on_the_points() -> None:
    row = _row(_candidate(H))
    assert row["rmse_m"] == 0.0 and row["points"] == 12 and not row["beyond_horizon"]
    shifted = [[a + 30.0 * c for a, c in zip(H[0], H[2], strict=True)], H[1], H[2]]  # +30 m east
    assert _row(_candidate(shifted))["rmse_m"] == 30.0


def test_points_beyond_the_horizon_have_no_error_figure() -> None:
    row = _row(_candidate([[1, 0, 0], [0, 1, 0], [-0.001, 0, 1]]))
    assert row["beyond_horizon"] and row["rmse_m"] is None


def test_a_failed_candidate_is_counted_not_measured() -> None:
    failed = _candidate(None, "failed", {"code": "too_few_correspondences", "detail": "x"})
    report = evaluate(
        MANIFEST, {"faixa-a-par-1": failed}, {"faixa-a-gabarito-1": _gcp()}, ["faixa-a-par-1"]
    )
    row = report["pairs"][0]
    assert row["failure"] == "too_few_correspondences" and "rmse_m" not in row
    summary = report["splits"]["development"]["summary"]
    assert summary["positives_estimated"] == 0 and summary["median_rmse_m"] is None
