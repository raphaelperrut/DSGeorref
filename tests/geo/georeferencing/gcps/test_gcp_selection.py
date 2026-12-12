"""EPIC-052 Lote 1: the final GCPs balance quality, coverage, diversity and conditioning, and
every discard says why (REQ-GCP-001, ADR-045)."""

import copy
import json
import math
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.georeferencing.domain.gcps import (
    REASONS,
    GcpSelectionSettings,
    gcp_selection_document,
    parse_gcp_selection_document,
    select_gcps,
)
from dsgeorref_geo.contexts.georeferencing.domain.homography import (
    GeoreferencingError,
    parse_profile,
)

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
SCHEMA = json.loads((CONTRACT / "gcp-selection.schema.json").read_text(encoding="utf-8"))
PROFILE_SCHEMA = json.loads((CONTRACT / "matching-profile.schema.json").read_text("utf-8"))
H = np.array([[2.0, 0.05, 600000.0], [0.04, -2.0, 7400000.0], [1e-6, 2e-6, 1.0]])
SIZE = (2000, 2000)
SETTINGS = GcpSelectionSettings(grid=4, per_cell=3, min_spacing=0.02, max_residual_factor=3.0,
                                max_condition=100.0)  # fmt: skip


def _project(points: np.ndarray) -> np.ndarray:
    mapped = np.c_[points, np.ones(len(points))] @ H.T
    return mapped[:, :2] / mapped[:, 2:]


def _scene(seed: int = 7):
    """Spread points, a dense cluster in one corner, three gross outliers the estimator
    rejected and one inlier with a residual far above the others."""
    rng = np.random.default_rng(seed)
    src = np.r_[rng.uniform(0, 2000, (40, 2)), rng.uniform(0, 250, (30, 2))]
    dst = _project(src) + rng.normal(0, 2.0, (len(src), 2))
    inliers = np.ones(len(src), bool)
    inliers[[2, 11, 45]] = False
    dst[[2, 11, 45]] += 500.0
    dst[5] += 60.0  # still an inlier for the estimator, but 30x the median residual
    return src, dst, inliers


def test_spatial_gcp_balance_discard_reasons_conditioning() -> None:
    """REQ-GCP-001: the final GCPs balance quality, coverage, diversity and conditioning;
    the used and the discarded points, with their reasons, are exported."""
    src, dst, inliers = _scene()
    selection = select_gcps(src, dst, inliers, H, SIZE, SETTINGS)
    points, used = selection.points, selection.used
    # every correspondence is used or discarded with exactly one known reason
    assert len(points) == len(src)
    assert all(p.reason is None or p.reason in REASONS for p in points)
    reasons = {i: p.reason for i, p in enumerate(points)}
    assert all(reasons[i] == "estimator_outlier" for i in (2, 11, 45))
    assert reasons[5] == "high_residual"  # quality
    # coverage: never more than per_cell in a cell; the dense corner is capped
    cells = [p.cell for p in used]
    assert max(cells.count(c) for c in set(cells)) <= SETTINGS.per_cell
    corner = [i for i in range(40, 70) if i != 45]
    assert sum(reasons[i] is None for i in corner) <= SETTINGS.per_cell
    assert any(reasons[i] == "cell_quota" for i in corner)
    # quality within a cell: what the quota left out is never better than what it kept
    for cell in set(cells):
        kept = max(p.residual_m or 0 for p in used if p.cell == cell)
        quota = [p.residual_m for p in points if p.cell == cell and p.reason == "cell_quota"]
        assert all(kept <= r for r in quota)
    # diversity: no two GCPs closer than min_spacing of the diagonal
    spacing = SETTINGS.min_spacing * math.hypot(*SIZE)
    for a in used:
        assert all(math.dist(a.target_px, b.target_px) >= spacing for b in used if b is not a)
    # conditioning: spread GCPs are well conditioned; GCPs along a line are flagged
    assert selection.well_conditioned and selection.condition_number < 10
    line = np.c_[np.linspace(50, 1950, 30), 1000 + np.random.default_rng(1).normal(0, 3, 30)]
    flat = select_gcps(line, _project(line), [True] * 30, H, SIZE, SETTINGS)
    assert len(flat.used) >= 4 and not flat.well_conditioned
    # exported: schema-valid, read back, the same selection every time
    document = gcp_selection_document(selection, "par", "a" * 64)
    jsonschema.validate(document, SCHEMA)
    assert document["summary"]["discarded"] == {
        r: sum(p.reason == r for p in points) for r in REASONS
    }
    assert len(document["used"]["target_px"]) + len(document["discarded"]["reason"]) == len(src)
    again = parse_gcp_selection_document(json.loads(json.dumps(document)))
    assert len(again.used) == len(used) and again.well_conditioned
    assert gcp_selection_document(select_gcps(src, dst, inliers, H, SIZE, SETTINGS), "par",
                                  "a" * 64) == document  # fmt: skip


def test_the_selection_never_touches_its_inputs_nor_the_homography() -> None:
    src, dst, inliers = _scene()
    before = (src.copy(), dst.copy(), inliers.copy(), H.copy())
    select_gcps(src, dst, inliers, H, SIZE, SETTINGS)
    for a, b in zip(before, (src, dst, inliers, H), strict=True):
        assert np.array_equal(a, b)


def test_a_point_beyond_the_horizon_and_edge_cases() -> None:
    src = np.array([[0.0, 0.0], [10.0, 10.0], [1999.0, 1999.0], [2500.0, -40.0]])
    horizon = H.copy()
    horizon[2] = [-1e-3, 0.0, 1.0]  # x > 1000 maps beyond the horizon
    selection = select_gcps(src, _project(src), [True] * 4, horizon, SIZE, SETTINGS)
    beyond = [p for p in selection.points if p.residual_m is None]
    assert beyond and all(p.reason == "high_residual" for p in beyond)
    assert selection.condition_number is None and not selection.well_conditioned  # < 4 used
    with pytest.raises(GeoreferencingError):
        select_gcps(src, src[:3], [True] * 4, H, SIZE, SETTINGS)


def test_a_document_that_does_not_add_up_is_refused() -> None:
    src, dst, inliers = _scene()
    document = gcp_selection_document(select_gcps(src, dst, inliers, H, SIZE, SETTINGS), "p",
                                      "a" * 64)  # fmt: skip
    for change in (
        lambda d: d["summary"].update(used=d["summary"]["used"] + 1),
        lambda d: d["discarded"]["reason"].__setitem__(0, "porque_sim"),
        lambda d: d["used"]["cell"].pop(),
        lambda d: d.update(schema_version="9.9.9"),
    ):
        broken = copy.deepcopy(document)
        change(broken)
        with pytest.raises(GeoreferencingError):
            parse_gcp_selection_document(broken)
    example = json.loads((CONTRACT / "examples/gcp-selection.example.json").read_text("utf-8"))
    jsonschema.validate(example, SCHEMA)
    assert parse_gcp_selection_document(example).used


def test_matching_profile_1_3_0_carries_the_selection() -> None:
    path = CONTRACT / "examples/matching-profile-ia-0.3.0.example.json"
    document = json.loads(path.read_text("utf-8"))
    jsonschema.validate(document, PROFILE_SCHEMA)
    assert parse_profile(document).gcp_selection == GcpSelectionSettings(4, 8, 0.02, 3.0, 100.0)
    none = document | {"gcp_selection": None}
    assert parse_profile(none).gcp_selection is None
    for bad in (
        {k: v for k, v in document.items() if k != "gcp_selection"},  # 1.3.0 requires it
        document | {"gcp_selection": {**document["gcp_selection"], "grid": 0}},
        document | {"gcp_selection": {**document["gcp_selection"], "extra": 1}},
    ):
        with pytest.raises(GeoreferencingError):
            parse_profile(bad)
    older = json.loads((CONTRACT / "examples/matching-profile-ia-0.2.0.example.json").read_text())
    assert parse_profile(older).gcp_selection is None  # 1.2.0 and before: no selection
