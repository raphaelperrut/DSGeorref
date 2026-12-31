"""EPIC-024 Lote 3: the SGV decision from a homography-candidate 1.1.0 document."""

import copy
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import sgv
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.geometry import project

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
PROFILE_DOC = json.loads((SGV / "examples/sgv-profile.example.json").read_text(encoding="utf-8"))
PROFILE = sgv.parse_sgv_profile(PROFILE_DOC)
SCHEMA = json.loads((ROOT / "contracts/domain/sgv-verdict.schema.json").read_text(encoding="utf-8"))
CANDIDATE_SCHEMA = json.loads(
    (
        ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/"
        "homography-candidate.schema.json"
    ).read_text(encoding="utf-8")
)
SIZE, GSD, UTM = (5400, 5280), 2.54, "EPSG:32723"
c, s = GSD * np.cos(np.radians(8)), GSD * np.sin(np.radians(8))
FAITHFUL = np.array([[c, s, 184000.0], [s, -c, 8538000.0], [2e-13, 1e-13, 1.0]])
GRID = np.array([(x, y) for x in np.linspace(400, 5000, 8) for y in np.linspace(400, 4900, 8)])


def candidate(
    h: np.ndarray | None = FAITHFUL, points: np.ndarray = GRID, noise: float = 1.0
) -> dict:
    """A homography-candidate 1.1.0 document around a known homography."""
    estimated = h is not None
    if estimated:
        mapped, _ = project(h, points)
        mapped = mapped + np.random.default_rng(5).normal(0, noise, mapped.shape)
    document = {
        "schema_version": "1.1.0",
        "candidate_id": "par-teste",
        "status": "estimated" if estimated else "failed",
        "target": {
            "sha256": "1" * 64,
            "width": SIZE[0],
            "height": SIZE[1],
            "pixel_space": "target_pixel_corner_origin",
        },
        "reference": {
            "sha256": "2" * 64,
            "crs": UTM,
            "axis_order": "easting_northing",
            "unit": "metre",
            "window": [180000.0, 8520000.0, 202000.0, 8542000.0],
        },
        "profile": {"profile_id": "classico", "profile_version": "0.1.0", "sha256": "3" * 64},
        "homography": h.tolist() if estimated else None,
        "failure": None
        if estimated
        else {"code": "too_few_correspondences", "detail": "3 correspondências"},
        "correspondences": {
            "target_features": 9000,
            "reference_features": 30000,
            "candidates": 2 * len(points) if estimated else 3,
            "inliers": len(points) if estimated else 0,
        },
        "residuals": {"inlier_rmse_target_px": 0.5, "inlier_rmse_reference_m": 1.2}
        if estimated
        else None,
        "inliers": {"target_px": points.tolist(), "reference_xy": mapped.tolist()}
        if estimated
        else None,
        "determinism": {"seed": 7, "libraries": {"opencv": "5.1.0"}},
        "window_origin": {"source": "manifest", "rank": None, "origin": None, "score": None},
    }
    jsonschema.validate(document, CANDIDATE_SCHEMA)
    return document


def _checked(verdict: sgv.Verdict, estimated: bool = True) -> dict:
    document = sgv.verdict_document(verdict)
    jsonschema.validate(document, SCHEMA)
    assert (
        sgv.verdict_document(sgv.parse_verdict(document, estimated)) == document
    )  # re-reads exactly
    return document


def test_a_faithful_candidate_is_accepted() -> None:
    document = _checked(sgv.verify(candidate(), PROFILE, GSD, UTM))
    assert document["verdict"] == "accepted" and document["failure_class"] is None
    assert all(g["passed"] for g in document["hard_gates"])
    assert len(document["review_gates"]) == 16 and all(
        g["outcome"] == "accept" for g in document["review_gates"]
    )


def test_a_mirrored_candidate_is_rejected_whatever_the_rest() -> None:
    mirrored = FAITHFUL @ np.array([[-1, 0, SIZE[0]], [0, 1, 0], [0, 0, 1]], float)
    document = _checked(sgv.verify(candidate(mirrored), PROFILE, GSD, UTM))
    assert document["verdict"] == "rejected" and document["failure_class"] == "implausible_geometry"
    assert [g["name"] for g in document["hard_gates"] if not g["passed"]] == ["no_reflection"]


def test_no_homography_is_rejected_as_no_candidate() -> None:
    document = _checked(sgv.verify(candidate(None), PROFILE, GSD, UTM), estimated=False)
    assert document["verdict"] == "rejected" and document["failure_class"] == "no_candidate"
    assert document["review_gates"] == [] and all(
        v["value"] is None for v in document["metrics"].values()
    )


def test_a_failed_candidate_with_counted_inliers_is_no_candidate() -> None:
    document = candidate(None)
    document["correspondences"]["inliers"] = 5  # degenerate set: counted, never listed
    document["failure"] = {"code": "degenerate_configuration", "detail": "além do horizonte"}
    jsonschema.validate(document, CANDIDATE_SCHEMA)
    verdict = _checked(sgv.verify(document, PROFILE, GSD, UTM), estimated=False)
    assert verdict["verdict"] == "rejected" and verdict["failure_class"] == "no_candidate"


def test_the_gray_zone_gives_reviewable_never_accepted() -> None:
    tight = copy.deepcopy(PROFILE_DOC)
    tight["review"]["loo_max_shift_m"] = {"accept": 0.01, "reject": 1000.0}
    document = _checked(sgv.verify(candidate(), sgv.parse_sgv_profile(tight), GSD, UTM))
    assert document["verdict"] == "reviewable" and document["failure_class"] is None
    gray = [g["name"] for g in document["review_gates"] if g["outcome"] == "review"]
    assert gray == ["loo_max_shift_m"]


def test_a_review_gate_past_reject_rejects_with_its_class() -> None:
    document = _checked(sgv.verify(candidate(), PROFILE, GSD * 1.6, UTM))  # wrong scale: area
    assert document["verdict"] == "rejected" and document["failure_class"] == "implausible_geometry"
    assert any(
        g["name"] == "area_log_ratio" and g["outcome"] == "reject" for g in document["review_gates"]
    )


def test_a_prior_far_away_rejects_as_out_of_context() -> None:
    far = (300000.0, 8300000.0, 330000.0, 8330000.0)
    document = _checked(sgv.verify(candidate(), PROFILE, GSD, UTM, context=far))
    assert document["verdict"] == "rejected" and document["failure_class"] == "out_of_context"


def test_the_evidence_digest_binds_what_decided() -> None:
    doc = candidate()
    first, again = (
        sgv.verify(doc, PROFILE, GSD, UTM),
        sgv.verify(copy.deepcopy(doc), PROFILE, GSD, UTM),
    )
    assert (
        first.evidence_digest == again.evidence_digest
        and first.candidate_sha256 == again.candidate_sha256
    )
    other_context = sgv.verify(
        doc, PROFILE, GSD, UTM, context=(175000.0, 8515000.0, 205000.0, 8545000.0)
    )
    assert other_context.evidence_digest != first.evidence_digest
    noisier = sgv.verify(candidate(noise=2.0), PROFILE, GSD, UTM)
    assert noisier.candidate_sha256 != first.candidate_sha256


@pytest.mark.parametrize("case", ["old_version", "count_mismatch", "bad_inliers", "zero_gsd"])
def test_inputs_the_sgv_cannot_read_fail_closed(case: str) -> None:
    doc, gsd = candidate(), GSD
    if case == "old_version":
        doc["schema_version"] = "1.0.0"
    elif case == "count_mismatch":
        doc["correspondences"]["inliers"] = 10
    elif case == "bad_inliers":
        doc["inliers"]["reference_xy"][0] = ["a", 1]
    else:
        gsd = 0.0
    with pytest.raises(sgv.SgvError):
        sgv.verify(doc, PROFILE, gsd, UTM)


def test_quality_profile_metric_threshold_gate_lineage() -> None:
    """REQ-QUAL-002: each image keeps what was measured, the limits, the gates and the profile."""
    document = _checked(sgv.verify(candidate(), PROFILE, GSD, UTM))
    assert document["profile"]["profile_id"] == PROFILE_DOC["profile_id"]
    assert document["profile"]["profile_version"] == PROFILE_DOC["profile_version"]
    assert len(document["profile"]["sha256"]) == len(document["candidate_sha256"]) == 64
    assert {g["name"] for g in document["review_gates"]} == set(PROFILE_DOC["review"])
    for gate in document["review_gates"]:
        limits = PROFILE_DOC["review"][gate["name"]]
        assert (gate["accept"], gate["reject"]) == (limits["accept"], limits["reject"])
        assert gate["value"] == document["metrics"][gate["name"]]["value"]
        assert gate["outcome"] in ("accept", "review", "reject")
    assert all({"name", "passed", "value", "limit"} <= set(g) for g in document["hard_gates"])
    # another limit is another profile: the verdict says which one it was
    changed = copy.deepcopy(PROFILE_DOC)
    changed["review"]["loo_max_shift_m"] = {"accept": 0.01, "reject": 1000.0}
    other = _checked(sgv.verify(candidate(), sgv.parse_sgv_profile(changed), GSD, UTM))
    assert other["profile"]["sha256"] != document["profile"]["sha256"]
    assert other["candidate_sha256"] == document["candidate_sha256"]
