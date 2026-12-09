"""EPIC-048 Lote 2: a person's review of the marginal metadata (REQ-MTD-001). A review
names its version by SHA-256, changes each field once and gives a new version; the
schema and the domain refuse the same reviews."""

import copy
import hashlib
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands import (
    metadata_review_file,
)
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/metadados-marginais"
EXAMPLES = CONTRACT / "examples"
PARENT = EXAMPLES / "marginal-metadata.example.json"
REVIEW = EXAMPLES / "metadata-review.example.json"
SCHEMA = json.loads((CONTRACT / "metadata-review.schema.json").read_text(encoding="utf-8"))
METADATA = json.loads((CONTRACT / "marginal-metadata.schema.json").read_text(encoding="utf-8"))


def _json(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def _apply(review: dict[str, Any]) -> dict[str, Any]:
    parent_sha = hashlib.sha256(PARENT.read_bytes()).hexdigest()
    return mg.apply_review(_json(PARENT), parent_sha, mg.parse_review(review))


def test_the_example_review_gives_the_reviewed_example() -> None:
    review = _json(REVIEW)
    jsonschema.validate(review, SCHEMA)
    new = _apply(review)
    assert new == _json(EXAMPLES / "marginal-metadata-revisado.example.json")
    jsonschema.validate(new, METADATA)
    assert new["parent_sha256"] == hashlib.sha256(PARENT.read_bytes()).hexdigest()
    assert new["review"] == {
        "author": "Owner",
        "reason": "conferido com a foto",
        "created": "2026-12-09",
    }
    status = {f["name"]: f["status"] for f in new["fields"]}
    assert status["photo_number"] == "reviewed" and status["altitude_m"] == "rejected"
    assert status["roll"] == "proposed"  # untouched fields keep their status
    date = next(f for f in new["fields"] if f["name"] == "date")
    assert (date["value"], date["method"]["kind"], date["confidence"]) == (
        "1965-05-12",
        "manual",
        1.0,
    )
    assert date["region"] == "r004"  # an edit stays in its region
    rejected = next(f for f in new["fields"] if f["name"] == "altitude_m")
    assert rejected["value"] == 9100.0  # a rejection keeps the reading, as history


REFUSED_BY_BOTH: list[Callable[[dict[str, Any]], None]] = [
    lambda r: r.update(extra=1),
    lambda r: r.update(author=""),
    lambda r: r.update(changes=[]),
    lambda r: r.update(parent_sha256="abc"),
    lambda r: r["changes"].append({"action": "accept"}),
    lambda r: r["changes"].append({"action": "edit", "field": 1}),
    lambda r: r["changes"].append({"action": "drop", "field": 1}),
    lambda r: r["changes"].append(
        {"action": "add", "name": "heading", "raw": "45", "region": None}
    ),
    lambda r: r["changes"].append({"action": "accept", "field": -1}),
]
REFUSED_BY_THE_DOMAIN: list[Callable[[dict[str, Any]], None]] = [
    lambda r: r.update(created="2026-02-30"),
    lambda r: r["changes"].append({"action": "reject", "field": 0}),  # field 0 twice
]
REFUSED_ON_APPLY: list[Callable[[dict[str, Any]], None]] = [
    lambda r: r.update(parent_sha256="ab" * 32),  # another version
    lambda r: r["changes"].append({"action": "accept", "field": 99}),
    lambda r: r["changes"].append({"action": "edit", "field": 6, "raw": "focal"}),
    lambda r: r["changes"].__setitem__(1, {"action": "accept", "field": 4}),  # date: no value
    lambda r: r["changes"].append(
        {"action": "add", "name": "scale", "raw": "1:5000", "region": None}
    ),
]


@pytest.mark.parametrize("change", REFUSED_BY_BOTH)
def test_the_schema_and_the_domain_refuse_the_same(change: Callable[[dict], None]) -> None:
    bad = _json(REVIEW)
    change(bad)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, SCHEMA)
    with pytest.raises(hg.GeoreferencingError):
        mg.parse_review(bad)


@pytest.mark.parametrize("change", REFUSED_BY_THE_DOMAIN)
def test_the_domain_refuses_what_the_schema_cannot_say(change: Callable[[dict], None]) -> None:
    bad = _json(REVIEW)
    change(bad)
    with pytest.raises(hg.GeoreferencingError):
        mg.parse_review(bad)


@pytest.mark.parametrize("change", REFUSED_ON_APPLY)
def test_a_review_that_does_not_fit_its_version_is_refused(change: Callable[[dict], None]) -> None:
    bad = _json(REVIEW)
    change(bad)
    jsonschema.validate(bad, SCHEMA)
    with pytest.raises(mg.ReviewRefused):
        _apply(bad)


def test_reviews_chain_and_never_overwrite(tmp_path: Path) -> None:
    first = tmp_path / "v2.json"
    report, code = metadata_review_file(PARENT, REVIEW, first)
    assert code == 0 and report["sha256"] == hashlib.sha256(first.read_bytes()).hexdigest()
    again, code = metadata_review_file(PARENT, REVIEW, first)
    assert "nunca é sobrescrita" in again["problems"][0]
    assert (
        code == 3
        and first.read_bytes()
        == (EXAMPLES / "marginal-metadata-revisado.example.json").read_bytes()
    )
    second = copy.deepcopy(_json(REVIEW))
    second.update(parent_sha256=report["sha256"], changes=[{"action": "accept", "field": 1}])
    path = tmp_path / "revisao-2.json"
    path.write_text(json.dumps(second), encoding="utf-8")
    env, out = {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO()
    argv = [
        "ops",
        "metadata-review",
        str(first),
        "--review",
        str(path),
        "--out",
        str(tmp_path / "v3.json"),
    ]
    assert main.main(argv, env, out, io.StringIO()) == 0
    third = json.loads(out.getvalue())["document"]
    assert third["parent_sha256"] == report["sha256"]
    assert [f["status"] for f in third["fields"]][:2] == ["reviewed", "reviewed"]
    stale = ["ops", "metadata-review", str(PARENT), "--review", str(path)]
    stale += ["--out", str(tmp_path / "v4.json")]
    assert main.main(stale, env, io.StringIO(), io.StringIO()) == 3  # it names v2, not v1
    assert not (tmp_path / "v4.json").exists()
