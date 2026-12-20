"""EPIC-111 Lote 1: the camera profile, the pinhole model over a terrain model and the rule
of the product (ADR-062, REQ-ORT-001, decisions D2, D3 and D5)."""

import copy
import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.georeferencing.domain import camera as cam
from dsgeorref_geo.contexts.georeferencing.domain.homography.errors import GeoreferencingError

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/ortorretificacao"
AST10 = ROOT / "infra/cameras/ast10-kc1b.json"
ORTHO = ROOT / "infra/ortho-profiles/ortorretificacao-0.2.0.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def nadir(height_m: float = 9600.0, tilt_deg: float = 0.0) -> cam.Pose:
    """A camera looking down, top of the photo to the north, tilted about the east axis."""
    down = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    t = math.radians(tilt_deg)
    tilt = np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]])
    return cam.pose_of(tilt @ down, [220000.0, 8500000.0, height_m], 3600.0, [2700.0, 2640.0])


def hills(east: Any, north: Any) -> Any:
    return 700 + 400 * np.sin(np.asarray(east) / 3000.0) * np.cos(np.asarray(north) / 2500.0)


def test_camera_profile_fixed_preset_or_bounded_estimation() -> None:
    """REQ-ORT-001: the AST-10 profile fixes the focal length from the camera's 152.4 mm and
    the 600 dpi scan, 3600 px, with nothing estimated; a profile for another collection only
    bounds the focal length the photos will estimate; both put the principal point at the
    centre of the image, pixel as area, with no distortion."""
    schema = _load(CONTRACT / "camera-profile.schema.json")
    ast10 = _load(AST10)
    jsonschema.validate(ast10, schema)
    fixed = cam.parse_camera_profile(ast10)
    assert (fixed.profile_id, fixed.mode) == ("ast10-kc1b", "fixed")
    assert fixed.focal_px == pytest.approx(3600.0) and fixed.min_px == fixed.max_px
    assert fixed.principal_point(5400, 5280) == (2700.0, 2640.0)
    other = _load(CONTRACT / "examples/camera-profile-estimado.example.json")
    jsonschema.validate(other, schema)
    estimated = cam.parse_camera_profile(other)
    assert estimated.mode == "estimated" and estimated.focal_px is None
    assert (estimated.min_px, estimated.max_px) == (1500.0, 8000.0)


def _changed(document: dict[str, Any], **changes: Any) -> dict[str, Any]:
    broken = copy.deepcopy(document)
    broken.update(changes)
    return broken


AST10_DOC = _load(AST10)
BROKEN_PROFILES = {
    "mixed": _changed(AST10_DOC, focal={"mode": "fixed", "focal_mm": 152.4, "min_px": 1}),
    "zero": _changed(AST10_DOC, focal={"mode": "fixed", "focal_mm": 0, "scan_dpi": 600}),
    "bounds": _changed(AST10_DOC, focal={"mode": "estimated", "min_px": 900, "max_px": 800}),
    "mode": _changed(AST10_DOC, focal={"mode": "guessed", "min_px": 1, "max_px": 2}),
    "principal": _changed(AST10_DOC, principal_point=[2700, 2640]),
    "distortion": _changed(AST10_DOC, distortion={"k1": 0.0}),
    "version": _changed(AST10_DOC, schema_version="2.0.0"),
}
PROFILE_SCHEMA_BLIND = {"bounds"}


@pytest.mark.parametrize("case", sorted(BROKEN_PROFILES))
def test_a_broken_camera_profile_fails_closed(case: str) -> None:
    with pytest.raises(GeoreferencingError):
        cam.parse_camera_profile(BROKEN_PROFILES[case])
    if case not in PROFILE_SCHEMA_BLIND:
        schema = _load(CONTRACT / "camera-profile.schema.json")
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(BROKEN_PROFILES[case]))


def test_photo_to_ground_and_back_over_a_terrain_model() -> None:
    """A ray through a photo point meets the hills where the projection of that ground point
    falls, to well under a millimetre, at a tilt and over 800 m of relief."""
    for pose in (nadir(), nadir(tilt_deg=3.0)):
        column, row = np.meshgrid(np.linspace(100, 5300, 9), np.linspace(100, 5180, 9))
        east, north = pose.to_ground(column.ravel(), row.ravel(), hills, iterations=30)
        assert np.isfinite(east).all()
        back_c, back_r = pose.project(east, north, hills(east, north))
        assert np.max(np.hypot(back_c - column.ravel(), back_r - row.ravel())) < 1e-3
    assert nadir().tilt_deg == pytest.approx(0.0, abs=1e-9)
    assert nadir(tilt_deg=3.0).tilt_deg == pytest.approx(3.0)
    assert nadir().altitude_m == 9600.0
    centre_c, centre_r = nadir().project(np.array([220000.0]), np.array([8500000.0]), np.zeros(1))
    assert (centre_c[0], centre_r[0]) == (2700.0, 2640.0)  # the nadir is the principal point
    above_c, _ = nadir().project(np.array([220000.0]), np.array([8500000.0]), np.array([1e4]))
    assert np.isnan(above_c[0])  # a point behind the camera has no image
    north_c, north_r = nadir().project(np.array([220000.0]), np.array([8501000.0]), np.zeros(1))
    assert north_r[0] < 2640.0 and north_c[0] == pytest.approx(2700.0)  # north is up


def test_a_pose_must_be_a_proper_rotation_and_a_positive_focal() -> None:
    eye = np.eye(3)
    with pytest.raises(GeoreferencingError, match="ortonormal"):
        cam.pose_of(np.diag([1.0, 1.0, -1.0]), [0, 0, 1], 3600.0, [1, 1])  # a reflection
    with pytest.raises(GeoreferencingError, match="ortonormal"):
        cam.pose_of(eye * 2, [0, 0, 1], 3600.0, [1, 1])
    with pytest.raises(GeoreferencingError, match="focal"):
        cam.pose_of(eye, [0, 0, 1], 0.0, [1, 1])
    with pytest.raises(GeoreferencingError, match="3x3"):
        cam.pose_of(eye[:2], [0, 0, 1], 3600.0, [1, 1])
    with pytest.raises(GeoreferencingError, match="finitos"):
        cam.pose_of(eye, [0, math.nan, 1], 3600.0, [1, 1])


def test_the_rule_of_the_product_in_order() -> None:
    """D2, D5: the orthophoto only comes from an accepted homography, with the terrain
    model covering the area, enough relief and a plausible pose; otherwise the homography,
    with the first reason that failed."""
    document = _load(ORTHO)
    jsonschema.validate(document, _load(CONTRACT / "ortho-profile.schema.json"))
    profile = cam.parse_ortho_profile(document)
    assert profile.provisional and profile.min_relief_m == 200 and profile.percentiles == (2, 98)
    assert (profile.fit.points, profile.fit.threshold_px) == ("putatives", 10.0)
    good = cam.camera_gates(profile, 9650.0, 1.2, 3.1, 480)
    assert all(g.passed for g in good) and [g.gate for g in good] == [
        "altitude",
        "tilt",
        "reprojection",
        "points",
    ]
    low = cam.camera_gates(profile, 3000.0, 1.2, 3.1, 480)
    answers = [
        cam.choose(profile, False, 1.0, 600.0, good),
        cam.choose(profile, True, None, 600.0, good),
        cam.choose(profile, True, 0.5, 600.0, good),
        cam.choose(profile, True, 1.0, 104.0, good),
        cam.choose(profile, True, 1.0, 600.0, low),
        cam.choose(profile, True, 1.0, 600.0, None),
        cam.choose(profile, True, 1.0, 600.0, good),
    ]
    assert [(a.product, a.reason) for a in answers] == [
        ("homography", "homography_not_accepted"),
        ("homography", "dem_missing"),
        ("homography", "dem_missing"),
        ("homography", "relief_below_threshold"),
        ("homography", "camera_implausible"),
        ("homography", "camera_implausible"),
        ("orthophoto", "orthophoto"),
    ]
    assert {a.reason for a in answers} == set(cam.REASONS) - {"orthophoto_reviewable"}
    nan = cam.camera_gates(profile, math.nan, math.nan, math.nan, 0)
    assert not any(g.passed for g in nan)


BROKEN_RULES = {
    "percentiles": lambda d: d["relief"].update(percentiles=[98, 2]),
    "altitude": lambda d: d["camera"].update(altitude_m=[11000]),
    "tilt": lambda d: d["camera"].update(max_tilt_deg=0),
    "points": lambda d: d["camera"].update(min_points=2),
    "coverage": lambda d: d["dem"].update(min_coverage=1.5),
    "extra": lambda d: d["camera"].update(max_roll_deg=3),
    "provisional": lambda d: d.update(provisional="sim"),
    "fit_points": lambda d: d["fit"].update(points="todos"),
    "fit_threshold": lambda d: d["fit"].update(threshold_px=0),
    "fit_steps": lambda d: d["fit"].update(focal_steps=1),
}
RULE_SCHEMA_BLIND = {"percentiles"}


@pytest.mark.parametrize("case", sorted(BROKEN_RULES))
def test_a_broken_ortho_profile_fails_closed(case: str) -> None:
    document = copy.deepcopy(_load(ORTHO))
    BROKEN_RULES[case](document)
    with pytest.raises(GeoreferencingError):
        cam.parse_ortho_profile(document)
    if case not in RULE_SCHEMA_BLIND:
        schema = _load(CONTRACT / "ortho-profile.schema.json")
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(document))


def test_the_camera_pose_example_agrees_with_its_schema() -> None:
    example = _load(CONTRACT / "examples/camera-pose.example.json")
    jsonschema.validate(example, _load(CONTRACT / "camera-pose.schema.json"))
    pose = cam.pose_of(
        example["rotation"], example["centre"], example["focal_px"], example["principal_point"]
    )
    assert pose.tilt_deg == pytest.approx(0.0) and pose.altitude_m == 9600.0


def test_a_reviewable_homography_becomes_an_orthophoto_only_where_the_profile_says() -> None:
    """ADR-062 D22 (the Owner's decision of 19/12/2026): with `accept_reviewable` (profile
    0.3.0) a homography the SGV sent to review becomes an orthophoto when everything else of
    the rule passes; a rejected one never does; without it (0.2.0) nothing changes."""
    document = _load(ORTHO.with_name("ortorretificacao-0.3.0.json"))
    jsonschema.validate(document, _load(CONTRACT / "ortho-profile.schema.json"))
    lets = cam.parse_ortho_profile(document)
    old = cam.parse_ortho_profile(_load(ORTHO))
    assert lets.accept_reviewable and not old.accept_reviewable
    good = cam.camera_gates(lets, 9650.0, 1.2, 3.1, 480)
    low = cam.camera_gates(lets, 9650.0, 1.2, 25.0, 480)  # reprojection out of tolerance
    answers = [
        cam.choose(lets, False, 1.0, 600.0, good, reviewable=True),
        cam.choose(lets, False, 1.0, 600.0, low, reviewable=True),
        cam.choose(lets, False, 1.0, 104.0, good, reviewable=True),
        cam.choose(lets, False, 1.0, 600.0, good),  # rejected
        cam.choose(old, False, 1.0, 600.0, good, reviewable=True),
        cam.choose(lets, True, 1.0, 600.0, good),
    ]
    assert [(a.product, a.reason) for a in answers] == [
        ("orthophoto", "orthophoto_reviewable"),
        ("homography", "camera_implausible"),
        ("homography", "relief_below_threshold"),
        ("homography", "homography_not_accepted"),
        ("homography", "homography_not_accepted"),
        ("orthophoto", "orthophoto"),
    ]
    for wrong in ({k: v for k, v in document.items() if k != "accept_reviewable"},
                  {**_load(ORTHO), "accept_reviewable": True},
                  {**document, "accept_reviewable": "sim"}):  # fmt: skip
        with pytest.raises(GeoreferencingError):
            cam.parse_ortho_profile(wrong)
