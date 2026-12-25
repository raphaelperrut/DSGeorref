"""EPIC-050 Lote 2: an external matcher (the AI matcher of BC-009) in place of RootSIFT.

The external matcher here is a stand-in built from the classic features themselves, so the
test needs no model: what is checked is the port, not a network. Its correspondences go
through the same estimation, the candidate names the matcher (schema 1.3.0, now 1.4.0), and whatever
it returns outside the masks is dropped by georeferencing, not trusted to the matcher.
"""

import dataclasses
import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from dsgeorref_geo.contexts.georeferencing.adapters.pipeline import PairInput, georeference_pair
from dsgeorref_geo.contexts.georeferencing.adapters.vision.correspondences import _upright
from dsgeorref_geo.contexts.georeferencing.adapters.vision.features import detect
from dsgeorref_geo.contexts.georeferencing.adapters.vision.matching import match
from dsgeorref_geo.contexts.georeferencing.domain.homography import (
    GeoreferencingError,
    MapFrame,
    MatcherUse,
    candidate_document,
    parse_candidate,
)
from numpy.typing import NDArray

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SCHEMA = json.loads(
    (
        ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/"
        "homography-candidate.schema.json"
    ).read_text(encoding="utf-8")
)
UTM = MapFrame("EPSG:32723")
USE = MatcherUse(
    matcher_id="disk-lightglue",
    matcher_version="1.0.0",
    capability="ia-lightglue@1.0.0",
    pack_id="disk-lightglue-onnx",
    pack_version="1.0.0",
    pack_sha256="c" * 64,
    runtime="onnxruntime",
    runtime_version="1.32.0",
    determinism_level="BOUNDED_NONDETERMINISTIC",
)
Points = NDArray[np.float64]


class StandIn:
    """RootSIFT dressed as an external matcher; optionally adds points outside the masks."""

    def __init__(self, profile, junk: int = 0, uneven: bool = False):
        self.profile, self.junk, self.uneven = profile, junk, uneven

    def match(self, target, target_mask, reference, reference_mask):
        det = self.profile.detection
        args = (det.tile_px, det.tile_overlap_px, det.max_features_per_tile)
        a, b = detect(target, target_mask, *args), detect(reference, reference_mask, *args)
        found = match(a, b, target.shape, self.profile.matching, 7)
        ta, rb = a.xy[found.target], b.xy[found.reference]
        if self.junk:  # far outside both images: must never reach the estimator
            far = np.full((self.junk, 2), -50.0)
            ta, rb = np.vstack([ta, far]), np.vstack([rb, far])
        if self.uneven:
            rb = rb[:-1]
        return ta, rb, len(a), len(b)


def _input(pair) -> PairInput:
    return PairInput(
        "par-externo", pair.target, "1" * 64, 2.5, pair.reference, "2" * 64, UTM, pair.bounds
    )


def _error_m(candidate, pair) -> float:
    grid = np.array([(x, y) for x in (0, 600, 1200) for y in (0, 550, 1100)], float)
    mapped = np.array([candidate.homography.apply(x, y) for x, y in grid])
    return float(np.hypot(*(mapped - pair.truth(grid)).T).max())


def test_external_correspondences_make_a_named_candidate(pair, profile) -> None:
    candidate = georeference_pair(_input(pair), profile, (StandIn(profile), USE))
    document = candidate_document(candidate)
    jsonschema.validate(document, SCHEMA)
    assert document["schema_version"] == "1.4.0" and document["levels"] is None
    assert document["matcher"]["pack_sha256"] == "c" * 64
    assert candidate_document(parse_candidate(document)) == document  # lossless
    assert candidate.status == "estimated" and _error_m(candidate, pair) < 6.0
    classic = georeference_pair(_input(pair), profile)
    classic_document = candidate_document(classic)
    assert classic_document["schema_version"] == "1.4.0" and classic_document["matcher"] is None


def test_points_outside_the_masks_never_reach_the_estimator(pair, profile) -> None:
    clean = georeference_pair(_input(pair), profile, (StandIn(profile), USE))
    dirty = georeference_pair(_input(pair), profile, (StandIn(profile, junk=500), USE))
    assert dirty.counts == clean.counts and dirty.homography == clean.homography


def test_uneven_lists_are_an_error_not_a_guess(pair, profile) -> None:
    with pytest.raises(ValueError, match="tamanhos diferentes"):
        georeference_pair(_input(pair), profile, (StandIn(profile, uneven=True), USE))


def test_the_candidate_contract_keeps_matcher_and_version_together(pair, profile) -> None:
    document = candidate_document(georeference_pair(_input(pair), profile, (StandIn(profile), USE)))
    for broken, message in (
        ({**document, "schema_version": "1.2.0"}, "matcher existe só"),
        ({k: v for k, v in document.items() if k != "matcher"}, "matcher existe só"),
        ({k: v for k, v in document.items() if k != "estimation"}, "estimation existe só"),
        ({**document, "matcher": {**document["matcher"], "pack_sha256": "x"}}, "fora do formato"),
        ({**document, "matcher": {**document["matcher"], "extra": "1"}}, "chaves"),
    ):
        with pytest.raises(GeoreferencingError, match=message):
            parse_candidate(broken)
    pyramid = dataclasses.replace(USE, determinism_level="SEEDED")
    assert parse_candidate({**document, "matcher": dataclasses.asdict(pyramid)}).matcher == pyramid


def test_a_photo_that_lies_the_other_way_is_shown_upright(pair, profile) -> None:
    """EPIC-101: a matcher that only knows photos near the reference's orientation."""

    class Upright(StandIn):
        seen: tuple[int, int]

        def match(self, target, target_mask, reference, reference_mask):
            self.seen = target.shape
            assert target.shape == target_mask.shape
            return super().match(target, target_mask, reference, reference_mask)

    straight, turned = Upright(profile), Upright(profile)
    flat = georeference_pair(_input(pair), profile, (straight, USE))
    for degrees in (180.0, 30.0):
        told = dataclasses.replace(_input(pair), turn_deg=degrees)
        candidate = georeference_pair(told, profile, (turned, USE))
        # what it saw was turned; the homography is still of the photo as it is
        assert (turned.seen == straight.seen) == (degrees == 180.0)
        assert candidate.status == "estimated" and _error_m(candidate, pair) < 6.0
    assert flat.status == "estimated"


def test_the_turn_brings_the_points_back() -> None:
    matrix, (width, height) = _upright((40, 60), 90.0)  # 60 wide, 40 high, clockwise
    assert (width, height) == (40, 60)
    top_left = matrix[:, :2] @ [0.0, 0.0] + matrix[:, 2]
    assert np.allclose(top_left, [39.0, 0.0])  # it goes to the top right
