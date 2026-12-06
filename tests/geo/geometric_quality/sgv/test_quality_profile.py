"""EPIC-025 Lote 1: the QualityProfile contract (sgv-profile 2.0.0) — lineage, calibration
and the rule that an audited clone only tightens its parent (REQ-QUAL-004)."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import sgv

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
SCHEMA = json.loads((CONTRACT / "sgv-profile.schema.json").read_text(encoding="utf-8"))
OFFICIAL = json.loads((CONTRACT / "examples/sgv-profile.example.json").read_text(encoding="utf-8"))
PARENT = sgv.parse_sgv_profile(OFFICIAL)
CALIBRATION = {
    "corpus_id": "ast10-mi1991",
    "corpus_digest": "8fca2cb9da7182deea78796dbf383b91ae419daa77efd4636a5e173b3053894e",
    "split": "development",
    "report_sha256": "a" * 64,
}
Doc = dict[str, Any]


def valid(document: Doc) -> sgv.SgvProfile:
    jsonschema.validate(document, SCHEMA)
    return sgv.parse_sgv_profile(document)


def clone(**review: tuple[float, float]) -> Doc:
    """A custom clone of the official example, tightening the given gates."""
    document = copy.deepcopy(OFFICIAL)
    document["profile_id"] = "sgv-aerofoto-historica-rigido"
    document["profile_version"] = "1.0.0"
    document["lineage"] = {
        "origin": "custom",
        "parent": {
            "profile_id": PARENT.profile_id,
            "profile_version": PARENT.profile_version,
            "sha256": PARENT.sha256,
        },
        "author": "operador-teste",
        "created": "2026-12-06",
        "justification": "projeto que exige aceite mais conservador",
    }
    for name, (accept, reject) in review.items():
        document["review"][name] = {"accept": accept, "reject": reject}
    return document


def test_quality_profile_immutable_version_hash_calibration_clone() -> None:
    """REQ-QUAL-004: the example is an official, provisional first version; its SHA-256
    covers lineage and calibration; a stricter clone of it passes the clone rule."""
    assert PARENT.lineage.origin == "official" and PARENT.lineage.parent is None
    assert PARENT.provisional and PARENT.calibration is None
    jsonschema.validate(OFFICIAL, SCHEMA)
    other = copy.deepcopy(OFFICIAL)
    other["lineage"]["justification"] += "."
    assert sgv.parse_sgv_profile(other).sha256 != PARENT.sha256  # the hash binds lineage
    child = valid(clone(transfer_error_p50_m=(30, 120), coverage_hull=(0.5, 0.2)))
    assert sgv.clone_violations(child, PARENT) == []


def test_a_calibrated_profile_is_not_provisional() -> None:
    document = copy.deepcopy(OFFICIAL)
    document["provisional"], document["calibration"] = False, CALIBRATION
    profile = valid(document)
    assert profile.calibration is not None and profile.calibration.split == "development"


def _set(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        node: Any = document
        for key in keys:
            node = node[key]
        node[last] = value

    return change


BAD = {
    "not_provisional_without_calibration": _set("provisional", False),
    "calibration_on_another_split": lambda d: d.update(
        calibration={**CALIBRATION, "split": "holdout_blind"}
    ),
    "calibration_bad_digest": lambda d: d.update(calibration={**CALIBRATION, "corpus_digest": "x"}),
    "custom_without_parent": _set("lineage.origin", "custom"),
    "unknown_origin": _set("lineage.origin", "community"),
    "empty_author": _set("lineage.author", " "),
    "bad_date": _set("lineage.created", "06/12/2026"),
    "bad_parent_sha": _set(
        "lineage.parent", {"profile_id": "x-y", "profile_version": "1.0.0", "sha256": "z"}
    ),
    "lineage_key_missing": lambda d: d["lineage"].pop("justification"),
    "lineage_missing": lambda d: d.pop("lineage"),
    "bad_version": _set("profile_version", "v1"),
    "old_schema": _set("schema_version", "1.0.0"),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_malformed_lineage_or_calibration_fails_closed(case: str) -> None:
    document = copy.deepcopy(OFFICIAL)
    BAD[case](document)
    with pytest.raises(sgv.SgvError):
        sgv.parse_sgv_profile(document)
    if case != "empty_author":  # the schema cannot tell blank from text
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(document, SCHEMA)


def test_a_clone_keeps_another_id() -> None:
    document = clone()
    document["profile_id"] = PARENT.profile_id
    with pytest.raises(sgv.SgvError):
        sgv.parse_sgv_profile(document)


LOOSER = {
    "min_inliers": lambda d: d["hard_limits"].update(min_inliers=10),
    "lower_is_better_accept": _set("review.transfer_error_p50_m", {"accept": 60, "reject": 150}),
    "lower_is_better_reject": _set("review.nonaffine_residual_m", {"accept": 30, "reject": 150}),
    "higher_is_better_accept": _set("review.coverage_hull", {"accept": 0.3, "reject": 0.1}),
    "higher_is_better_reject": _set("review.inlier_ratio", {"accept": 0.3, "reject": 0.05}),
    "measurement": _set("measurement.jacobian_grid", 11),
    "stratum": _set("applies_to.stratum", {"decade": 1970}),
    "input_class": _set("applies_to.input_class", "satellite"),
    "provisional": lambda d: d.update(provisional=False, calibration=CALIBRATION),
    "wrong_parent": _set("lineage.parent.sha256", "b" * 64),
    "official_origin": lambda d: d["lineage"].update(origin="official"),
}


@pytest.mark.parametrize("case", sorted(LOOSER))
def test_a_clone_that_loosens_or_drifts_is_refused(case: str) -> None:
    document = clone()
    LOOSER[case](document)
    violations = sgv.clone_violations(valid(document), PARENT)
    assert violations and len(violations) <= 2, violations  # provisional also moves calibration
