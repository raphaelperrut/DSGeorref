"""EPIC-023 Lote 1: matching profile, homography candidate, coordinate spaces and seeds."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.georeferencing.domain import homography as h

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia"
Doc = dict[str, Any]


def _json(name: str) -> Doc:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


PROFILE_SCHEMA = _json("matching-profile.schema.json")
CANDIDATE_SCHEMA = _json("homography-candidate.schema.json")
PROFILE = _json("examples/matching-profile.example.json")
ESTIMATED = _json("examples/homography-candidate.example.json")
FAILED = _json("examples/homography-candidate-failed.example.json")
UTM = h.MapFrame("EPSG:32723")


def _set(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        node: Any = document
        for key in keys:
            node = node[int(key)] if key.isdigit() else node[key]
        if value is _DROP:
            node.pop(last)
        else:
            node[int(last) if last.isdigit() else last] = value

    return change


_DROP = object()


def test_schemas_and_examples_agree_with_the_domain() -> None:
    for schema, examples in (
        (PROFILE_SCHEMA, [PROFILE]),
        (CANDIDATE_SCHEMA, [ESTIMATED, FAILED]),
    ):
        jsonschema.Draft202012Validator.check_schema(schema)
        for example in examples:
            jsonschema.validate(example, schema)
    profile = h.parse_profile(PROFILE)
    assert profile.estimation.method == "USAC_MAGSAC" and profile.provisional
    assert profile.matching.spatial_quota is None and profile.sha256 == h.profile_digest(PROFILE)
    for example in (ESTIMATED, FAILED):
        candidate = h.parse_candidate(example)
        assert h.candidate_document(candidate) == example
        assert candidate.profile == (profile.profile_id, profile.profile_version, profile.sha256)
    assert h.parse_candidate(FAILED).status == "failed"


def test_inliers_count_and_window_origin_travel_with_the_candidate() -> None:
    candidate = h.parse_candidate(ESTIMATED)
    assert candidate.inliers is not None and len(candidate.inliers) == candidate.counts[3]
    assert candidate.window_origin == h.WindowOrigin("search", 1, "coarse_match", 0.6522)
    off = copy.deepcopy(ESTIMATED)
    off["correspondences"]["inliers"] = 9
    with pytest.raises(h.GeoreferencingError, match="contagem"):
        h.parse_candidate(off)


def test_example_seed_is_derived_from_its_inputs_req_sdr_001() -> None:
    profile = h.parse_profile(PROFILE)
    candidate = h.parse_candidate(ESTIMATED)
    expected = h.derive_seed(
        profile.seed_base, candidate.target_sha256, candidate.reference_sha256, profile.sha256
    )
    assert candidate.seed == expected


PROFILE_CASES = {
    "version": _set("schema_version", "2.0.0"),
    "descriptor": _set("detection.descriptor", "orb"),
    "estimator": _set("estimation.method", "LMEDS"),
    "ratio_zero": _set("matching.ratio", 0),
    "ratio_above_one": _set("matching.ratio", 1.5),
    "confidence_one": _set("estimation.confidence", 1.0),
    "too_few_minimum": _set("estimation.min_correspondences", 3),
    "gsd_zero": _set("preparation.working_gsd_m", 0),
    "missing_quota": _set("matching.spatial_quota", _DROP),
    "bool_as_int": _set("detection.tile_px", True),
    "nir_grayscale": _set("preparation.grayscale", "all_bands"),
    "small_tile": _set("detection.tile_px", 128),
}


@pytest.mark.parametrize("case", sorted(PROFILE_CASES))
def test_profile_fails_closed_in_domain_and_schema(case: str) -> None:
    document = copy.deepcopy(PROFILE)
    PROFILE_CASES[case](document)
    with pytest.raises(h.GeoreferencingError):
        h.parse_profile(document)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, PROFILE_SCHEMA)


def test_profile_digest_tracks_every_parameter() -> None:
    changed = copy.deepcopy(PROFILE)
    changed["estimation"]["threshold_px"] = 4.0
    assert h.parse_profile(changed).sha256 != h.parse_profile(PROFILE).sha256
    reordered = json.loads(json.dumps(PROFILE, sort_keys=True))
    assert h.profile_digest(reordered) == h.profile_digest(PROFILE)


CANDIDATE_CASES: dict[str, tuple[Doc, Callable[[Doc], None]]] = {
    "estimated_with_failure": (ESTIMATED, _set("failure", {"code": "no_overlap", "detail": "x"})),
    "estimated_without_residuals": (ESTIMATED, _set("residuals", None)),
    "estimated_without_homography": (ESTIMATED, _set("homography", None)),
    "failed_with_homography": (FAILED, _set("homography", ESTIMATED["homography"])),
    "failed_without_failure": (FAILED, _set("failure", None)),
    "unknown_failure_code": (FAILED, _set("failure.code", "fallback_affine")),
    "crs_not_epsg": (ESTIMATED, _set("reference.crs", "UTM 23S")),
    "axis_order": (ESTIMATED, _set("reference.axis_order", "northing_easting")),
    "pixel_space": (ESTIMATED, _set("target.pixel_space", "working_pixel")),
    "window_inverted": (ESTIMATED, _set("reference.window", [10.0, 0.0, 0.0, 10.0])),
    "bad_sha": (ESTIMATED, _set("target.sha256", "ABC")),
    "no_libraries": (ESTIMATED, _set("determinism.libraries", {})),
    "homography_2x3": (ESTIMATED, _set("homography", [[1, 0, 0], [0, 1, 0]])),
    "estimated_without_inliers": (ESTIMATED, _set("inliers", None)),
    "failed_with_inliers": (FAILED, _set("inliers", ESTIMATED["inliers"])),
    "inliers_uneven": (
        ESTIMATED,
        _set("inliers.reference_xy", ESTIMATED["inliers"]["reference_xy"][:5]),
    ),
    "origin_unknown": (ESTIMATED, _set("window_origin.source", "palpite")),
    "origin_manifest_with_rank": (FAILED, _set("window_origin.rank", 1)),
}


@pytest.mark.parametrize("case", sorted(CANDIDATE_CASES))
def test_candidate_fails_closed(case: str) -> None:
    base, change = CANDIDATE_CASES[case]
    document = copy.deepcopy(base)
    change(document)
    with pytest.raises(h.GeoreferencingError):
        h.parse_candidate(document)
    if case not in ("window_inverted", "inliers_uneven", "origin_manifest_with_rank"):
        # the schema cannot compare values or list lengths
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(document, CANDIDATE_SCHEMA)


def test_homography_is_normalised_and_maps_target_pixels_to_map_coordinates() -> None:
    scaled = h.Homography.of([[5.08, 0, 400000], [0, -5.08, 17000000], [0, 0, 2]], UTM)
    assert scaled.matrix[2] == (0.0, 0.0, 1.0)
    assert scaled.apply(0, 0) == (200000.0, 8500000.0)
    assert scaled.apply(100, 100) == pytest.approx((200254.0, 8499746.0))


@pytest.mark.parametrize(
    "rows",
    [
        [[1, 2, 3], [2, 4, 6], [0, 0, 1]],  # singular
        [[1, 0, 0], [0, 1, 0], [0, 0, 0]],  # h33 zero
        [[float("nan"), 0, 0], [0, 1, 0], [0, 0, 1]],
        [[1, 0, 0], [0, 1, 0]],
        [[1, 0, "0"], [0, 1, 0], [0, 0, 1]],
        [[True, 0, 0], [0, 1, 0], [0, 0, 1]],
    ],
)
def test_degenerate_homographies_are_refused(rows: Any) -> None:
    with pytest.raises(h.GeoreferencingError):
        h.Homography.of(rows, UTM)


def test_a_point_beyond_the_horizon_is_never_a_coordinate() -> None:
    tilted = h.Homography.of([[1, 0, 0], [0, 1, 0], [-0.001, 0, 1]], UTM)
    assert tilted.apply(500, 0) == pytest.approx((1000.0, 0.0))
    with pytest.raises(h.GeoreferencingError, match="horizonte"):
        tilted.apply(1000, 0)


@pytest.mark.parametrize("crs", ["", "32723", "EPSG:", "epsg:32723", "EPSG:32723+5773"])
def test_map_frame_requires_an_epsg_crs_adr_041(crs: str) -> None:
    with pytest.raises(h.GeoreferencingError):
        h.MapFrame(crs)


def test_seeds_are_deterministic_bounded_and_input_sensitive() -> None:
    a, b = "a" * 64, "b" * 64
    seed = h.derive_seed(7, a, b)
    assert seed == h.derive_seed(7, a, b) and 0 <= seed < 2**31 - 1
    assert seed != h.derive_seed(8, a, b) and seed != h.derive_seed(7, b, a)
    for base, hashes in ((-1, (a,)), (2**31, (a,)), (True, (a,)), (7, ()), (7, ("XYZ",))):
        with pytest.raises(h.GeoreferencingError):
            h.derive_seed(base, *hashes)  # type: ignore[arg-type]
