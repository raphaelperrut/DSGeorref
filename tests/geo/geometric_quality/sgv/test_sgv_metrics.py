"""EPIC-024 Lote 2: the SGV metrics and hard gates on constructed geometries."""

import json
from pathlib import Path

import numpy as np
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import sgv
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.checks import hard_gates
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.evidence import Evidence
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.geometry import project
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.measures import measure

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
PROFILE = sgv.parse_sgv_profile(
    json.loads(
        (
            ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier/examples/"
            "sgv-profile.example.json"
        ).read_text(encoding="utf-8")
    )
)
SIZE, GSD = (5400, 5280), 2.54
WINDOW = (180000.0, 8520000.0, 202000.0, 8542000.0)
# A faithful vertical photo: 2.54 m/px, rotated 8 degrees, a touch of perspective (image ->
# UTM homographies keep the last row tiny: northings are in the millions).
c, s = GSD * np.cos(np.radians(8)), GSD * np.sin(np.radians(8))
FAITHFUL = np.array([[c, s, 184000.0], [s, -c, 8538000.0], [2e-13, 1e-13, 1.0]])


def _evidence(h=FAITHFUL, points=None, noise=1.0, candidates=None, **changes) -> Evidence:
    rng = np.random.default_rng(3)
    if points is None:
        points = np.array(
            [(x, y) for x in np.linspace(400, 5000, 8) for y in np.linspace(400, 4900, 8)]
        )
    mapped, _ = project(h, points)
    mapped = mapped + rng.normal(0, noise, mapped.shape)
    base = {
        "candidate_id": "teste",
        "estimated": True,
        "homography": h,
        "inliers": np.c_[points, mapped],
        "candidates": candidates or 2 * len(points),
        "size": SIZE,
        "gsd_m": GSD,
        "candidate_crs": "EPSG:32723",
        "reference_crs": "EPSG:32723",
        "window": WINDOW,
        "context": None,
    }
    base.update(changes)
    return Evidence(**base)


def _gates(e: Evidence) -> dict[str, sgv.HardGate]:
    return {g.name: g for g in hard_gates(e, measure(e, PROFILE), PROFILE)}


def test_a_faithful_photo_measures_well_and_passes_every_hard_gate() -> None:
    e = _evidence()
    m = measure(e, PROFILE)
    assert all(v is not None for v in m.values()) and set(m) == set(sgv.REVIEW_GATES)
    assert m["inlier_ratio"] == 0.5
    assert m["transfer_error_p50_m"] < 2.0 and m["transfer_error_p95_px"] < 1.5  # 1 m noise
    assert m["coverage_hull"] > 0.75 and m["coverage_cells"] == 1.0
    assert m["area_log_ratio"] < 0.05 and m["angle_deviation_deg"] < 1.0
    assert m["side_ratio"] < 1.02 and m["aspect_deviation"] < 0.02
    assert m["local_scale_ratio"] < 1.05 and m["anisotropy_p95"] < 1.02
    assert m["loo_max_shift_m"] < 3.0 and m["max_leverage"] < 0.1
    assert all(g.passed for g in _gates(e).values())


def test_clustered_inliers_cover_little_and_lean_on_few_points() -> None:
    corner = np.array(
        [(x, y) for x in np.linspace(400, 1400, 6) for y in np.linspace(400, 1400, 6)]
    )
    m = measure(_evidence(points=corner), PROFILE)
    assert m["coverage_hull"] < 0.05 and m["coverage_cells"] <= 2 / 16
    spread = measure(_evidence(), PROFILE)
    assert m["loo_max_shift_m"] > spread["loo_max_shift_m"]


def test_scale_off_the_declared_gsd_shows_in_the_area_ratio() -> None:
    m = measure(_evidence(gsd_m=GSD * 1.5), PROFILE)  # photo declared at the wrong scale
    assert m["area_log_ratio"] == pytest.approx(2 * np.log(1.5), abs=0.02)


def test_a_mirrored_photo_is_a_hard_reflection() -> None:
    mirrored = FAITHFUL @ np.array([[-1, 0, SIZE[0]], [0, 1, 0], [0, 0, 1]], float)
    gates = _gates(_evidence(h=mirrored))
    assert not gates["no_reflection"].passed and gates["no_foldover"].passed


def test_a_horizon_inside_the_photo_invalidates_the_model() -> None:
    tilted = FAITHFUL.copy()
    tilted[2] = [-1 / 2700, 0.0, 1.0]  # w = 0 along x = 2700, inside the image
    gates = _gates(
        _evidence(
            h=tilted,
            points=np.array(
                [(x, y) for x in (300, 900, 1500, 2100) for y in (500, 2000, 3500, 5000)]
            ),
        )
    )
    assert not gates["model_valid"].passed and not gates["no_foldover"].passed


def test_too_few_inliers_leave_metrics_missing_fail_closed() -> None:
    few = np.array([(500.0, 500.0), (4900.0, 500.0), (4900.0, 4800.0), (500.0, 4800.0)])
    e = _evidence(points=few)
    gates = _gates(e)
    assert not gates["metrics_present"].passed and not gates["min_inliers"].passed
    assert all(v is None for v in measure(e, PROFILE).values())


def test_no_homography_fails_every_gate_that_needs_one() -> None:
    e = _evidence(estimated=False, homography=None, inliers=np.zeros((0, 4)), candidates=6)
    gates = _gates(e)
    for name in (
        "metrics_present",
        "model_valid",
        "no_reflection",
        "no_foldover",
        "min_inliers",
        "within_context",
    ):
        assert not gates[name].passed, name
    assert gates["crs_coherent"].passed


def test_context_is_the_prior_when_declared_else_the_window() -> None:
    far_prior = (300000.0, 8300000.0, 330000.0, 8330000.0)
    assert _gates(_evidence())["within_context"].passed  # the matching window
    gate = _gates(_evidence(context=far_prior))["within_context"]
    assert not gate.passed and "informação prévia" in gate.detail
    shifted = FAITHFUL.copy()
    shifted[0, 2] += 40000  # the photo placed 40 km east of its window
    assert not _gates(_evidence(h=shifted))["within_context"].passed


def test_crs_must_match_the_reference() -> None:
    assert not _gates(_evidence(candidate_crs="EPSG:31983"))["crs_coherent"].passed
