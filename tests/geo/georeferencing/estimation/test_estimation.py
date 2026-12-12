"""EPIC-023 Lote 3: robust estimation and the homography candidate of a pair."""

import dataclasses
import json
from pathlib import Path

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.georeferencing.adapters.pipeline import PairInput, georeference_pair
from dsgeorref_geo.contexts.georeferencing.adapters.vision import estimation as adapter
from dsgeorref_geo.contexts.georeferencing.adapters.vision.estimation import estimate
from dsgeorref_geo.contexts.georeferencing.domain.homography import (
    IMPLEMENTATIONS,
    GeoreferencingError,
    MapFrame,
    candidate_document,
    parse_candidate,
    parse_profile,
)
from dsgeorref_geo.contexts.georeferencing.domain.homography.estimator import settings_digest
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
SCHEMA = json.loads((CONTRACT / "homography-candidate.schema.json").read_text(encoding="utf-8"))
PROFILE_SCHEMA = json.loads((CONTRACT / "matching-profile.schema.json").read_text("utf-8"))
UTM = MapFrame("EPSG:32723")
SHA_T, SHA_R = "1" * 64, "2" * 64


def _input(pair, **changes) -> PairInput:
    base = PairInput(
        "par-sintetico", pair.target, SHA_T, 2.5, pair.reference, SHA_R, UTM, pair.bounds
    )
    return dataclasses.replace(base, **changes)


def _checked(candidate):
    document = candidate_document(candidate)
    jsonschema.validate(document, SCHEMA)
    assert candidate_document(parse_candidate(document)) == document
    return document


def test_recovers_the_known_geometry_in_contract_spaces(pair, profile) -> None:
    candidate = georeference_pair(_input(pair), profile)
    document = _checked(candidate)
    assert document["status"] == "estimated" and candidate.counts[3] >= 40
    grid = np.array(
        [(x, y) for x in (0, 300, 600, 900, 1200) for y in (0, 275, 550, 825, 1100)], float
    )
    mapped = np.array([candidate.homography.apply(x, y) for x, y in grid])
    error = np.hypot(*(mapped - pair.truth(grid)).T)
    assert error.max() < 6.0  # whole photo, corners included, at a 4 m working GSD
    px, metres = candidate.residuals
    assert px < 2.0 and metres < 5.0
    assert set(document["determinism"]["libraries"]) == {
        "opencv",
        "numpy",
        "rasterio",
        "gdal",
        "pyproj",
        "proj",
    }


def test_same_inputs_same_candidate(pair, profile) -> None:
    first = candidate_document(georeference_pair(_input(pair), profile))
    assert candidate_document(georeference_pair(_input(pair), profile)) == first


def test_ransac_only_when_the_profile_names_it(pair, profile) -> None:
    ransac = dataclasses.replace(
        profile, estimation=dataclasses.replace(profile.estimation, method="RANSAC")
    )
    candidate = georeference_pair(_input(pair), ransac)
    assert candidate.status == "estimated"


def _profile_document(**estimation) -> dict:
    document = json.loads((CONTRACT / "examples/matching-profile.example.json").read_text("utf-8"))
    document |= {"schema_version": "1.2.0", "pyramid": None}
    document["estimation"] |= {"benchmark": None, **estimation}
    return document


def test_usac_magsac_default_explicit_ransac_no_silent_switch(
    pair, profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-EST-001 (ADR-045, EPIC-051): USAC_MAGSAC is the default; RANSAC runs only when
    the profile names it, a non-provisional profile names it only with a benchmark, the
    candidate says which estimator and implementation made it, and a failure of one
    estimator never becomes a run of the other."""
    for path in sorted((CONTRACT / "examples").glob("matching-profile*.json")):
        assert parse_profile(json.loads(path.read_text("utf-8"))).estimation.method == "USAC_MAGSAC"
    magsac = _checked(georeference_pair(_input(pair), profile))["estimation"]
    assert magsac["method"] == "USAC_MAGSAC" and magsac["threshold_px"] == 5.0
    assert magsac["implementation"]["implementation_id"] == "opencv-usac-magsac"
    assert magsac["implementation"]["sha256"] == settings_digest(
        magsac["implementation"]["settings"]
    )
    ransac_profile = dataclasses.replace(
        profile, estimation=dataclasses.replace(profile.estimation, method="RANSAC")
    )
    ransac = _checked(georeference_pair(_input(pair), ransac_profile))["estimation"]
    assert ransac["implementation"] == {
        "implementation_id": "opencv-ransac",
        "version": "1.0.0",
        "settings": dict(IMPLEMENTATIONS["RANSAC"].settings),
        "sha256": IMPLEMENTATIONS["RANSAC"].sha256,
    }
    # no silent switch: MAGSAC finding no model is a coded failure, RANSAC never runs
    monkeypatch.setattr(adapter, "_magsac", lambda *_args: (None, None))
    monkeypatch.setattr(adapter, "_ransac", lambda *_args: pytest.fail("RANSAC rodou"))
    failed = georeference_pair(_input(pair), profile)
    assert failed.failure == ("estimation_failed", "USAC_MAGSAC não achou modelo")
    assert failed.estimation is not None and failed.estimation.method == "USAC_MAGSAC"
    # D2: RANSAC in a profile that is not provisional needs the benchmark it rests on
    bench = {"path": "infra/benchmarks/x.json", "sha256": "a" * 64}
    for document, ok in (
        (_profile_document(method="RANSAC") | {"provisional": False}, False),
        (_profile_document(method="RANSAC", benchmark=bench) | {"provisional": False}, True),
        (_profile_document(method="RANSAC") | {"provisional": True}, True),
        (_profile_document() | {"provisional": False}, True),
    ):
        valid = jsonschema.Draft202012Validator(PROFILE_SCHEMA).is_valid(document)
        assert valid == ok
        if ok:
            raw = document["estimation"]["benchmark"]
            expected = None if raw is None else (raw["path"], raw["sha256"])
            assert parse_profile(document).estimation.benchmark == expected
        else:
            with pytest.raises(GeoreferencingError, match=r"exige estimation\.benchmark"):
                parse_profile(document)


def test_the_candidate_names_exactly_the_implementation_that_ran(pair, profile) -> None:
    document = _checked(georeference_pair(_input(pair), profile))
    for change in (
        lambda e: e["implementation"]["settings"].update(sampler="PROSAC"),
        lambda e: e["implementation"].update(version="9.9.9"),
        lambda e: e.update(method="RANSAC"),  # RANSAC with MAGSAC's implementation
        lambda e: e.pop("threshold_px"),
    ):
        broken = json.loads(json.dumps(document))
        change(broken["estimation"])
        with pytest.raises(GeoreferencingError):
            parse_candidate(broken)
    # every recorded setting is one the adapter executes
    for method in IMPLEMENTATIONS:
        assert adapter._check(method) == dict(IMPLEMENTATIONS[method].settings)


def test_a_window_outside_the_reference_is_a_coded_failure(pair, profile) -> None:
    _, ymin, xmax, ymax = pair.bounds
    away = (xmax + 10_000, ymin, xmax + 13_200, ymax)
    candidate = georeference_pair(_input(pair, window=away), profile)
    document = _checked(candidate)
    assert document["failure"]["code"] == "no_overlap" and document["homography"] is None


def test_a_blank_target_is_a_coded_failure(tmp_path: Path, pair, profile) -> None:
    blank = tmp_path / "branco.tif"
    with rasterio.open(
        blank,
        "w",
        driver="GTiff",
        width=1200,
        height=1100,
        count=1,
        dtype="uint8",
        crs="EPSG:32723",
        transform=from_origin(0, 1100, 1, 1),
    ) as out:
        out.write(np.full((1100, 1200), 128, np.uint8), 1)
    document = _checked(georeference_pair(_input(pair, target_path=blank), profile))
    assert document["failure"]["code"] == "too_few_features"


def _scene(n: int, outliers: int, seed: int = 0):
    rng = np.random.default_rng(seed)
    src = rng.random((n, 2)) * 900 + 50
    truth = np.array([[1.05, 0.1, 30.0], [-0.08, 0.97, 55.0], [2e-5, 1e-5, 1.0]])
    dst = cv2.perspectiveTransform(src.reshape(-1, 1, 2), truth).reshape(-1, 2)
    dst = dst + rng.normal(0, 0.5, dst.shape)
    dst[:outliers] = rng.random((outliers, 2)) * 1000
    return src, dst, truth


def test_estimation_tolerates_outliers_and_is_reproducible(profile) -> None:
    src, dst, truth = _scene(400, 200)
    first = estimate(src, dst, profile.estimation, 11)
    again = estimate(src, dst, profile.estimation, 11)
    assert first.failure is None and np.array_equal(first.matrix, again.matrix)
    assert first.inliers[200:].mean() > 0.95 and first.inliers[:200].mean() < 0.05
    probe = np.array([[100.0, 100.0], [900.0, 800.0]])
    got = cv2.perspectiveTransform(probe.reshape(-1, 1, 2), first.matrix).reshape(-1, 2)
    want = cv2.perspectiveTransform(probe.reshape(-1, 1, 2), truth).reshape(-1, 2)
    assert np.abs(got - want).max() < 1.0


def test_centring_keeps_far_coordinates_well_conditioned(profile) -> None:
    src, dst, truth = _scene(300, 0)
    far = dst + np.array([200_000.0, 8_500_000.0])  # UTM-sized numbers on one side
    found = estimate(src, far, profile.estimation, 3)
    probe = np.array([[500.0, 500.0]])
    got = cv2.perspectiveTransform(probe.reshape(-1, 1, 2), found.matrix).reshape(-1, 2)
    want = cv2.perspectiveTransform(probe.reshape(-1, 1, 2), truth).reshape(-1, 2) + far[0] - dst[0]
    assert np.abs(got - want).max() < 1.0


def test_too_few_and_collinear_points_fail_closed(profile) -> None:
    src, dst, _ = _scene(5, 0)
    assert estimate(src, dst, profile.estimation, 0).failure[0] == "too_few_correspondences"
    line = np.column_stack((np.arange(50.0), 2 * np.arange(50.0) + 3))
    assert estimate(line, line + 5, profile.estimation, 0).failure[0] == "degenerate_configuration"


def test_the_seed_reaches_magsac(profile) -> None:
    """Hard data, few iterations: different seeds may draw differently, equal seeds never."""
    src, dst, _ = _scene(200, 170, seed=5)
    hard = dataclasses.replace(profile.estimation, max_iterations=50)
    runs = {s: estimate(src, dst, hard, s) for s in range(8)}
    for s, run in runs.items():
        assert np.array_equal(run.inliers, estimate(src, dst, hard, s).inliers)
    assert len({run.inliers.tobytes() for run in runs.values()}) > 1


def test_a_cited_benchmark_is_the_file_in_the_repository() -> None:
    """EPIC-051 Lote 4: a profile that cites a benchmark names a file of this repository by
    its SHA-256, so the evidence of the estimator choice cannot drift from the profile."""
    import hashlib

    cited = 0
    for path in sorted((CONTRACT / "examples").glob("matching-profile*.json")):
        benchmark = parse_profile(json.loads(path.read_text("utf-8"))).estimation.benchmark
        if benchmark is None:
            continue
        cited += 1
        data = (ROOT / benchmark[0]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == benchmark[1], path.name
        assert json.loads(data)["decision"]["owner"].startswith("manter USAC_MAGSAC a 5 px")
    assert cited == 2  # matching-profile-ia-0.2.0 (EPIC-051) and 0.3.0 (EPIC-052)
