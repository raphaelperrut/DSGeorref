"""EPIC-047 Lote 2: coarse-to-fine refinement on the synthetic pair (REQ-MAT-001). The
photo is at 2.5 m and the reference at 2 m, so with a 4 m coarse level the pyramid goes
4 m → 2.5 m (the coarser native): the refinement must land closer to the truth, record
every level, keep the coarse candidate when a level does not improve, and never refine
what has no coarse homography."""

import copy
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from conftest import EXAMPLE, REF_GSD, TARGET_SIZE
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.intake import evidence_of
from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.adapters.refining import refine
from dsgeorref_geo.contexts.georeferencing.adapters.vision.features import Features
from dsgeorref_geo.contexts.georeferencing.adapters.vision.guided import guided_match
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg

CONTRACT = EXAMPLE.parent.parent
PYRAMID = EXAMPLE.parent / "matching-profile-piramide.example.json"
GRID = np.array(
    [
        (x, y)
        for x in np.linspace(50, TARGET_SIZE[0] - 50, 9)
        for y in np.linspace(50, TARGET_SIZE[1] - 50, 9)
    ]
)


def _profile(path: Path = PYRAMID, **pyramid) -> hg.MatchingProfile:
    document = json.loads(path.read_text(encoding="utf-8"))
    document["detection"].update(tile_px=512, tile_overlap_px=32)
    if "pyramid" in document and document["pyramid"] is not None:
        document["pyramid"].update(tile_px=512, tile_overlap_px=32, **pyramid)
    return hg.parse_profile(document)


def _pair(pair) -> pipeline.PairInput:
    return pipeline.PairInput(
        "sintetico", pair.target, "a" * 64, REF_GSD * 1.25, pair.reference, "b" * 64,
        hg.MapFrame("EPSG:32723"), pair.bounds,
    )  # fmt: skip


def _error_m(h: hg.Homography, pair) -> float:
    """Median distance to the truth over a grid of the photo, metres."""
    mapped = np.array([h.apply(x, y) for x, y in GRID])
    return float(np.median(np.linalg.norm(mapped - pair.truth(GRID), axis=1)))


def test_the_pyramid_refines_toward_the_truth(pair) -> None:
    coarse = pipeline.georeference_pair(_pair(pair), _profile(EXAMPLE))
    fine = pipeline.georeference_pair(_pair(pair), _profile())
    assert coarse.levels is None  # matching-profile 1.0.0: one level, levels null
    coarse_document = hg.candidate_document(coarse)
    assert coarse_document["schema_version"] == "1.4.0" and coarse_document["levels"] is None
    assert [(lv.gsd_m, lv.status) for lv in fine.levels] == [(4.0, "accepted"), (2.5, "accepted")]
    assert fine.levels[1].counts[3] >= fine.levels[0].counts[3]  # more inliers, finer
    # The synthetic coarse level is already sharp; the fine one stays under half a fine
    # pixel (the gain from far is in test_a_perturbed_coarse_homography_comes_back).
    assert _error_m(fine.homography, pair) < 0.5 * 2.5
    document = hg.candidate_document(fine)
    schema = json.loads((CONTRACT / "homography-candidate.schema.json").read_text())
    jsonschema.validate(document, schema)
    assert document["schema_version"] == "1.4.0" and hg.parse_candidate(document) == fine
    evidence = evidence_of(document, 2.5, "EPSG:32723", None)  # the SGV reads 1.4.0 too
    assert evidence is not None


def test_a_perturbed_coarse_homography_comes_back(pair) -> None:
    """Guided by a homography 15 m and 0.4° off, the fine level still finds the truth."""
    truth = pipeline.georeference_pair(_pair(pair), _profile())
    m = np.asarray(truth.homography.matrix)
    angle = np.radians(0.4)
    centre = np.array(pair.truth(np.array([[600.0, 550.0]]))[0])
    turn = np.array(
        [[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1]]
    )
    move = np.array([[1, 0, centre[0] + 15.0], [0, 1, centre[1] - 9.0], [0, 0, 1]])
    back = np.array([[1, 0, -centre[0]], [0, 1, -centre[1]], [0, 0, 1]])
    off = hg.Homography.of((move @ turn @ back @ m).tolist(), truth.homography.frame)
    assert _error_m(off, pair) > 10
    coarse = pipeline.Outcome(off, None, (100, 100, 50, 40), (8.0, 25.0), ())
    found, levels = refine(_pair(pair), _profile(), 1, coarse)
    assert [lv.status for lv in levels] == ["accepted", "accepted"]
    assert _error_m(found.homography, pair) < 1.25


def test_a_level_that_does_not_improve_keeps_the_coarse_candidate(pair) -> None:
    strict = pipeline.georeference_pair(_pair(pair), _profile(min_inliers=100000))
    coarse_only = pipeline.georeference_pair(_pair(pair), _profile(max_levels=1))
    assert [lv.status for lv in strict.levels] == ["accepted", "rejected"]
    assert "o perfil exige 100000" in strict.levels[1].reason
    assert strict.homography == coarse_only.homography  # never worse than the coarse
    assert strict.counts == coarse_only.counts and len(coarse_only.levels) == 1
    tight = pipeline.georeference_pair(_pair(pair), _profile(max_rmse_px=0.001))
    assert tight.levels[1].status == "rejected" and "resíduo" in tight.levels[1].reason


def test_nothing_is_refined_without_a_coarse_homography(pair) -> None:
    failed = pipeline.Outcome(None, ("too_few_correspondences", "3 pares"), (90, 80, 3, 0))
    found, levels = refine(_pair(pair), _profile(), 1, failed)
    assert found is failed
    assert len(levels) == 1 and levels[0].status == "failed" and "too_few" in levels[0].reason


def test_guided_matching_looks_only_where_the_homography_points() -> None:
    rng = np.random.default_rng(47)
    descriptors = rng.random((40, 128)).astype(np.float32)
    xy = rng.uniform(0, 500, (40, 2))
    a, b = Features(xy, descriptors), Features(xy + 3.0, descriptors.copy())
    found = guided_match(a, b, xy + 3.0, 5.0, 0.8)  # predicted right: every pair found
    assert list(found.target) == list(found.reference) == list(range(40))
    far = guided_match(a, b, xy + 40.0, 5.0, 0.8)  # predicted 40 px off: nothing within 5
    assert len(far) == 0


def test_candidate_levels_fail_closed(pair) -> None:
    document = hg.candidate_document(pipeline.georeference_pair(_pair(pair), _profile()))
    for change in (
        lambda d: d.pop("levels"),
        lambda d: d.update(levels=[]),
        lambda d: d["levels"][0].update(reason="sem motivo"),  # accepted with a reason
        lambda d: d["levels"][1].update(status="rejected"),  # rejected without one
        lambda d: d.update(schema_version="1.1.0"),  # 1.1.0 has no levels
    ):
        bad = copy.deepcopy(document)
        change(bad)
        with pytest.raises(hg.GeoreferencingError):
            hg.parse_candidate(bad)
