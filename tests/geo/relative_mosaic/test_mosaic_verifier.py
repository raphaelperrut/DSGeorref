"""The verifier of the relative mosaic (EPIC-101, ADR-075, REQ-RMV-001, 002, 004) and the
overlaps an alignment gives up."""

import itertools
import json
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.relative_mosaic.adapters.adjusting import settle
from dsgeorref_geo.contexts.relative_mosaic.adapters.verifying_command import verify_file
from dsgeorref_geo.contexts.relative_mosaic.domain.cycles import measure
from dsgeorref_geo.contexts.relative_mosaic.domain.graph import Edge
from dsgeorref_geo.contexts.relative_mosaic.domain.profile import MosaicError
from dsgeorref_geo.contexts.relative_mosaic.domain.quality import plausible
from dsgeorref_geo.contexts.relative_mosaic.domain.verifying import (
    check_step,
    parse_quality_profile,
    reached,
    verify,
)

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/contexts/relative_mosaic/geo/mosaico-relativo"
PROFILE = ROOT / "infra/mosaic-profiles/verificador-0.1.0.json"
SIDE = 1400.0
STEP = 600.0


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _shift(x: float, y: float) -> np.ndarray:
    return np.array([[1.0, 0.0, x], [0.0, 1.0, y], [0.0, 0.0, 1.0]])


def block(rows: int, cols: int, noise: float = 0.0) -> tuple[list[str], list[Edge]]:
    """A block of photos STEP apart, each overlapping the ones around it (diagonals too)."""
    rng = np.random.default_rng(3)
    at = {f"f{r}{c}": (c * STEP, r * STEP) for r in range(rows) for c in range(cols)}
    edges = []
    for (a, (xa, ya)), (b, (xb, yb)) in itertools.combinations(at.items(), 2):
        if max(abs(xa - xb), abs(ya - yb)) <= STEP:
            dx, dy = rng.normal(0, noise, 2) if noise else (0.0, 0.0)
            edges.append(Edge(a, b, 300, _shift(xa - xb + dx, ya - yb + dy)))
    return list(at), edges


def _sizes(names: list[str]) -> dict[str, tuple[float, float]]:
    return dict.fromkeys(names, (SIDE, SIDE))


def _wrong(edges: list[Edge], a: str, b: str, by: float) -> list[Edge]:
    return [
        Edge(e.a, e.b, e.inliers, _shift(by, 0) @ e.homography) if (e.a, e.b) == (a, b) else e
        for e in edges
    ]


GOOD = {
    "folded": [],
    "parts": 1,
    "residual_max_px": 10.0,
    "min_overlap_inliers": 80,
    "residual_median_px": 3.0,
    "local_cycles_p95_px": 5.0,
    "long_cycles_p95_px": 9.0,
    "dropped_overlaps_ratio": 0.0,
    "single_overlap_photos_ratio": 0.0,
    "articulation_photos_ratio": 0.0,
}


def test_relative_mosaic_quality_profile_independent_hard_and_reviewable_gates() -> None:
    """REQ-RMV-001 canonical test: a versioned profile of its own; every gate judges alone;
    a hard gate that fails rejects whatever the others say, and there is no score."""
    document = _json(PROFILE)
    schema = _json(CONTRACT / "relative-mosaic-quality-profile.schema.json")
    jsonschema.validate(document, schema)
    profile = parse_quality_profile(document)
    assert verify(profile, GOOD)["verdict"] == "accepted"
    for name, bad in (
        ("folded", ["f1"]),
        ("parts", 2),
        ("residual_max_px", 31.0),
        ("min_overlap_inliers", 59),
    ):
        found = verify(profile, {**GOOD, name: bad})  # all the others are perfect
        assert found["verdict"] == "rejected"
        assert sum(not g["passed"] for g in found["hard_gates"]) == 1
    for name, (accept, reject) in profile.review.items():
        assert verify(profile, {**GOOD, name: accept})["verdict"] == "accepted"
        assert verify(profile, {**GOOD, name: (accept + reject) / 2})["verdict"] == "reviewable"
        assert verify(profile, {**GOOD, name: reject * 1.01})["verdict"] == "rejected"
        assert verify(profile, {**GOOD, name: None})["verdict"] == "reviewable"  # not measured
    assert "score" not in json.dumps(verify(profile, GOOD))
    for change in (
        {"schema_version": "2.0.0"},
        {"extra": 1},
        {"hard": {"max_residual_px": 30}},
        {"search": {"min_photos": -1, "min_area_km2": 1}},
        {"review": {**document["review"], "residual_median_px": {"accept": 9, "reject": 9}}},
    ):
        with pytest.raises(MosaicError):
            parse_quality_profile({**document, **change})


def test_cycle_basis_budgeted_long_cycle_sampling_drift_percentiles_and_localization() -> None:
    """REQ-RMV-002 canonical test: local and long cycles are closed on the evidence alone,
    within a budget, with percentiles; the worst are located, down to the overlap to blame."""
    names, edges = block(4, 5)
    clean = measure(names, edges, _sizes(names), (1000, 1000), 30.0)
    assert clean["local"]["max_px"] < 1e-6 and clean["long"]["max_px"] < 1e-6
    assert clean["long"]["cycles"] > 0 and clean["suspects"] == []
    # one overlap 80 px off: every cycle through it opens by that much, and only it is blamed
    found = measure(names, _wrong(edges, "f11", "f12", 80.0), _sizes(names), (1000, 1000), 30.0)
    assert found["local"]["max_px"] == pytest.approx(80.0)
    assert [(s["a"], s["b"]) for s in found["suspects"]] == [("f11", "f12")]
    assert {"f11", "f12"} <= set(found["local"]["worst"][0]["photos"])
    # small errors add up along a long cycle more than around three photos
    noisy = measure(*block(4, 5, noise=3.0), _sizes(names), (1000, 1000), 30.0)
    assert 0 < noisy["local"]["p50_px"] <= noisy["local"]["p95_px"] <= noisy["local"]["max_px"]
    # the budget: fewer measured, all still counted, and always the same sample
    some = measure(names, edges, _sizes(names), (7, 3), 30.0)
    assert (some["local"]["measured"], some["long"]["measured"]) == (7, 3)
    assert some["local"]["cycles"] == clean["local"]["cycles"]
    assert some == measure(names, edges, _sizes(names), (7, 3), 30.0)


def test_an_overlap_that_contradicts_the_others_is_given_up() -> None:
    names, edges = block(4, 5, noise=1.0)
    bad = _wrong(edges, "f11", "f12", 120.0)
    solution = settle(names, bad, _sizes(names), 30.0, 0.1)
    assert solution.quality["passes"]
    assert [(e.a, e.b) for e, _ in solution.dropped] == [("f11", "f12")]
    assert solution.dropped[0][1] > 30.0 and len(solution.edges) == len(bad) - 1
    # without the right to give any up, the same lot is refused
    refused = settle(names, bad, _sizes(names), 30.0, 0.0)
    assert not refused.quality["passes"] and refused.dropped == []


def test_a_homography_that_collapses_a_photo_is_not_an_overlap() -> None:
    """Marks repeated in every scan gave three such pairs in a real lot of 103 photos: one
    photo thrown onto a point of the other, with up to 111 inliers."""
    size = (SIDE, SIDE)
    assert plausible(_shift(600.0, 20.0), size, 1.3)
    turned = np.array([[0.0, -1.1, 900.0], [1.1, 0.0, 5.0], [0.0, 0.0, 1.0]])
    assert plausible(turned, size, 1.3)  # any turn, and a little larger
    collapsed = np.array([[1e-4, 0.0, 191.0], [0.0, 1e-4, 665.0], [0.0, 0.0, 1.0]])
    assert not plausible(collapsed, size, 1.3)
    assert not plausible(np.diag([1.5, 1.5, 1.0]), size, 1.3)
    assert not plausible(np.diag([-1.0, 1.0, 1.0]), size, 1.3)  # mirrored


def _document(folder: Path, names: list[str], edges: list[Edge], **change: Any) -> Path:
    """A relative-mosaic document with only what the verifier reads."""
    solution = settle(names, edges, _sizes(names), 30.0, 0.0)
    mosaic = {
        "id": "componente-1",
        "photos": names,
        "quality": solution.quality,
        "dropped_overlaps": [],
        "state": "built",
        "raster_sha256": "a" * 64,
        "chosen_pixels": dict.fromkeys(names, 10000000),
        **change,
    }
    document = {
        "schema_version": "1.2.0",
        "work_scale": 1,
        "photos": [
            {"name": n, "path": f"{n}.tif", "width": int(SIDE), "height": int(SIDE)} for n in names
        ],
        "pairs": [
            {"a": e.a, "b": e.b, "inliers": e.inliers, "homography": e.homography.tolist()}
            for e in edges
        ],
        "weak_bridges_dropped": [],
        "mosaics": [mosaic],
    }
    path = folder / "mosaico-relativo.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_relative_component_promotion_lifecycle_and_no_image_acceptance_transfer(
    tmp_path: Path,
) -> None:
    """REQ-RMV-004 canonical test: candidate, verified, anchorable and anchored are reached one
    step at a time, and no photo is ever accepted because its mosaic was."""
    names, edges = block(3, 4)
    path = _document(tmp_path, names, edges)
    out = tmp_path / "veredito.json"
    report, code = verify_file(path, {"profile": PROFILE, "out": out, "gsd_m": 2.54})
    assert code == 0, report
    document = _json(out)
    jsonschema.validate(document, _json(CONTRACT / "relative-mosaic-verdict.schema.json"))
    (mosaic,) = document["mosaics"]
    assert mosaic["state"] == "anchorable" and mosaic["area_km2"] == pytest.approx(774.2)
    assert document["judges_photos"] is False
    assert isinstance(mosaic["photos"], int)  # how many, never a verdict on each
    # without the ground pixel, or with little ground, it is verified and no more
    assert verify_file(path, {"profile": PROFILE, "out": out})[1] == 0
    assert _json(out)["mosaics"][0]["state"] == "verified"
    profile = parse_quality_profile(_json(PROFILE))
    assert reached(profile, "accepted", 12, 599.0) == "verified"
    assert reached(profile, "accepted", 3, 5000.0) == "verified"
    assert reached(profile, "rejected", 40, 5000.0) == "candidate"
    # a rejected one stays a candidate
    bad = _document(tmp_path, names, _wrong(edges, "f00", "f01", 200.0))
    report, code = verify_file(bad, {"profile": PROFILE, "out": out, "gsd_m": 2.54})
    assert code == 3 and report["mosaics"][0]["state"] == "candidate"
    assert "residual" in report["mosaics"][0]["gates"]
    for before, after in (("candidate", "verified"), ("verified", "anchorable"),
                          ("anchorable", "anchored"), ("anchored", "candidate")):  # fmt: skip
        check_step(before, after)
    for before, after in (("candidate", "anchorable"), ("verified", "anchored"),
                          ("anchored", "verified"), ("candidate", "accepted")):  # fmt: skip
        with pytest.raises(MosaicError):
            check_step(before, after)


def test_the_verifier_refuses_what_it_cannot_read(tmp_path: Path) -> None:
    names, edges = block(2, 2)
    path = _document(tmp_path, names, edges)
    options = {"profile": PROFILE, "out": tmp_path / "v.json"}
    assert verify_file(path, {**options, "gsd_m": 0.0001})[1] == 1
    old = {**_json(path), "schema_version": "1.1.0"}
    path.write_text(json.dumps(old), encoding="utf-8")
    report, code = verify_file(path, options)
    assert code == 1 and "rode relative-mosaic de novo" in report["problems"][0]
