"""EPIC-024 Lote 1: SGV catalog, SGVProfile, SGVVerdict 2.0.0 and the tri-state rule."""

import copy
import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import sgv

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
Doc = dict[str, Any]


def _json(path: Path) -> Doc:
    return json.loads(path.read_text(encoding="utf-8"))


PROFILE_SCHEMA = _json(CONTRACT / "sgv-profile.schema.json")
VERDICT_SCHEMA = _json(ROOT / "contracts/domain/sgv-verdict.schema.json")
PROFILE = _json(CONTRACT / "examples/sgv-profile.example.json")
VERDICT = _json(CONTRACT / "examples/sgv-verdict.example.json")


def test_schemas_examples_and_domain_agree() -> None:
    for schema, example in ((PROFILE_SCHEMA, PROFILE), (VERDICT_SCHEMA, VERDICT)):
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(example, schema)
    profile = sgv.parse_sgv_profile(PROFILE)
    assert profile.provisional and profile.min_inliers == 15
    verdict = sgv.parse_verdict(VERDICT)
    assert verdict.verdict == "reviewable" and verdict.failure_class is None
    assert verdict.profile == (profile.profile_id, profile.profile_version, profile.sha256)
    assert sgv.verdict_document(verdict) == VERDICT


def test_the_schemas_follow_the_catalog() -> None:
    assert PROFILE_SCHEMA["properties"]["hard_gates"]["const"] == list(sgv.HARD_GATES)
    assert set(PROFILE_SCHEMA["properties"]["review"]["required"]) == set(sgv.REVIEW_GATES)
    assert VERDICT_SCHEMA["properties"]["metrics"]["propertyNames"]["enum"] == list(
        sgv.REVIEW_GATES
    )
    assert VERDICT_SCHEMA["properties"]["not_applicable"]["const"] == list(sgv.NOT_APPLICABLE)
    assert set(sgv.HARD_GATES.values()) | {c for _, c in sgv.REVIEW_GATES.values()} <= set(
        sgv.FAILURE_CLASSES
    )
    for metric, _ in sgv.REVIEW_GATES.values():  # REQ-SGVCAL-002
        assert metric.space and metric.unit and metric.direction and metric.normalization


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("transfer_error_p50_m", 40.0, "accept"),  # at the accept limit
        ("transfer_error_p50_m", 100.0, "review"),
        ("transfer_error_p50_m", 150.0, "review"),  # at the reject limit, still gray
        ("transfer_error_p50_m", 150.1, "reject"),
        ("coverage_hull", 0.40, "accept"),  # higher is better
        ("coverage_hull", 0.2, "review"),
        ("coverage_hull", 0.09, "reject"),
    ],
)
def test_review_outcome_follows_direction_and_gray_zone(
    name: str, value: float, expected: str
) -> None:
    accept, reject = sgv.parse_sgv_profile(PROFILE).review[name]
    assert sgv.outcome(name, value, accept, reject) == expected


def _gates(
    verdict: sgv.Verdict, hard_fail: str | None = None, outcome: str | None = None
) -> sgv.Verdict:
    hard = tuple(dataclasses.replace(g, passed=g.name != hard_fail) for g in verdict.hard_gates)
    review = tuple(
        dataclasses.replace(g, outcome=outcome) if outcome and g.name == "loo_max_shift_m" else g
        for g in verdict.review_gates
    )
    return dataclasses.replace(verdict, hard_gates=hard, review_gates=review)


def test_tri_state_rule_and_failure_classes() -> None:
    base = sgv.parse_verdict(VERDICT)
    accepted = _gates(base, outcome="accept")
    assert sgv.verdict_of(accepted.hard_gates, accepted.review_gates) == "accepted"
    hard = _gates(base, hard_fail="no_foldover")
    assert sgv.verdict_of(hard.hard_gates, hard.review_gates) == "rejected"
    assert sgv.failure_class_of(hard.hard_gates, hard.review_gates, True) == "implausible_geometry"
    review = _gates(base, outcome="reject")
    assert sgv.failure_class_of(review.hard_gates, review.review_gates, True) == "inaccurate_fit"
    assert sgv.failure_class_of(hard.hard_gates, hard.review_gates, False) == "no_candidate"
    gray = _gates(base)  # a gray zone never becomes accepted, even with every hard gate passed
    assert sgv.verdict_of(gray.hard_gates, gray.review_gates) == "reviewable"


def _set(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        node: Any = document
        for key in keys:
            node = node[int(key)] if key.isdigit() else node[key]
        node[int(last) if last.isdigit() else last] = value

    return change


BAD_PROFILES = {
    "hard_gate_removed": _set("hard_gates", list(sgv.HARD_GATES)[:-1]),
    "hard_gate_reordered": _set("hard_gates", list(reversed(list(sgv.HARD_GATES)))),
    "review_gate_missing": lambda d: d["review"].pop("loo_max_shift_m"),
    "gray_zone_inverted": _set("review.transfer_error_p50_m", {"accept": 200, "reject": 100}),
    "gray_zone_inverted_higher": _set("review.coverage_hull", {"accept": 0.1, "reject": 0.4}),
    "min_inliers_below_4": _set("hard_limits.min_inliers", 3),
    "margin": _set("hard_limits.context_margin", "none"),
    "version": _set("schema_version", "2.0.0"),
    "unknown_top_key": _set("min_inliers", 100000),  # misplaced: must not be ignored
    "unknown_limit_key": _set("hard_limits.max_inliers", 5),
    "unknown_measurement_key": _set("measurement.extra", 1),
    "unknown_review_key": _set("review.side_ratio.target", 1.0),
}


@pytest.mark.parametrize("case", sorted(BAD_PROFILES))
def test_profiles_fail_closed(case: str) -> None:
    document = copy.deepcopy(PROFILE)
    BAD_PROFILES[case](document)
    with pytest.raises(sgv.SgvError):
        sgv.parse_sgv_profile(document)
    if not case.startswith("gray_zone"):  # the schema cannot compare the two limits
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(document, PROFILE_SCHEMA)


def _review_index(name: str) -> int:
    return next(i for i, g in enumerate(VERDICT["review_gates"]) if g["name"] == name)


BAD_VERDICTS = {
    "verdict_not_implied": _set("verdict", "accepted"),
    "outcome_not_implied": _set(
        f"review_gates.{_review_index('loo_max_shift_m')}.outcome", "accept"
    ),
    "hard_gate_missing": lambda d: d["hard_gates"].pop(),
    "hard_gate_failed_but_reviewable": _set("hard_gates.0.passed", False),
    "failure_class_on_reviewable": _set("failure_class", "inaccurate_fit"),
    "metric_redeclared": _set("metrics.transfer_error_p50_m.unit", "px"),
    "metric_outside_catalog": _set("metrics.score_bonito", {"value": 1}),
    "review_repeated": lambda d: d["review_gates"].append(copy.deepcopy(d["review_gates"][0])),
    "not_applicable": _set("not_applicable", []),
    "version": _set("schema_version", "1.0.0"),
}


@pytest.mark.parametrize("case", sorted(BAD_VERDICTS))
def test_verdicts_that_disagree_with_their_gates_are_refused(case: str) -> None:
    document = copy.deepcopy(VERDICT)
    BAD_VERDICTS[case](document)
    with pytest.raises(sgv.SgvError):
        sgv.parse_verdict(document)


def test_the_governance_conformance_still_holds() -> None:
    """REQ-SGVCAL-007/009 checks on contracts/domain/sgv-verdict.schema.json survive 2.0.0."""
    assert "hard_gates" in VERDICT_SCHEMA["required"]
    assert "reviewable" in VERDICT_SCHEMA["properties"]["verdict"]["enum"]
