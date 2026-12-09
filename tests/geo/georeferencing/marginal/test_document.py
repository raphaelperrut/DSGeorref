"""EPIC-048 Lote 1: the `marginal-metadata` 1.0.0 contract (REQ-MTD-001). Every field has
its value, raw text, confidence, method, region and status; a first reading is all
proposed; the schema and the domain refuse the same documents."""

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.georeferencing.domain import homography as hg
from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/metadados-marginais"
EXAMPLE = CONTRACT / "examples/marginal-metadata.example.json"
REGIONS = CONTRACT / "examples/marginal-regions.example.json"
SCHEMA = json.loads((CONTRACT / "marginal-metadata.schema.json").read_text(encoding="utf-8"))
SHA = "ab" * 32


def _example() -> dict[str, Any]:
    document: dict[str, Any] = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    return document


def test_the_example_is_a_first_reading_of_the_example_regions() -> None:
    document = _example()
    jsonschema.validate(document, SCHEMA)
    found = mg.parse_metadata(document)
    regions = json.loads(REGIONS.read_text(encoding="utf-8"))
    assert found.regions_sha256 == hashlib.sha256(REGIONS.read_bytes()).hexdigest()
    assert (found.photo_sha256, found.mask_sha256) == (
        regions["photo"]["sha256"],
        regions["mask_sha256"],
    )
    ids = {region["id"] for region in regions["regions"]}
    assert {f["region"] for f in document["fields"]} - {None} <= ids
    assert found.parent_sha256 is None and {e.status for e in found.entries} == {"proposed"}
    # A two-digit year stays raw, with its reason: never guessed.
    date = next(f for f in document["fields"] if f["name"] == "date")
    assert date["value"] is None and "século" in date["problem"] and date["raw"] == "12.5.65"


def test_entries_keep_the_raw_text_and_never_guess() -> None:
    how = mg.method("ocr", "tesseract", "5.3.0")
    read = mg.entry("scale", "  ESC   1:60.000 ", 0.876543, how, "r001")
    assert (read["value"], read["raw"], read["confidence"]) == (60000, "ESC 1:60.000", 0.8765)
    unread = mg.entry("altitude_m", "H ilegível", 0.3, how, "r001")
    assert unread["value"] is None and unread["problem"] and unread["status"] == "proposed"


def _review(d: dict[str, Any]) -> None:
    d.update(
        parent_sha256=SHA,
        review={"author": "Owner", "reason": "conferido", "created": "2026-12-09"},
    )


REFUSED_BY_BOTH: list[Callable[[dict[str, Any]], None]] = [
    lambda d: d.update(extra=1),
    lambda d: d.update(schema_version="1.1.0"),
    lambda d: d.update(mask_sha256="xyz"),
    lambda d: d["photo"].update(width=0),
    lambda d: d["fields"][0].update(confidence=1.5),
    lambda d: d["fields"][0].update(name="heading"),
    lambda d: d["fields"][0].update(status="accepted"),
    lambda d: d["fields"][0].update(region="zona-1"),
    lambda d: d["fields"][0]["method"].update(kind="ia"),
    lambda d: d["fields"][0].pop("raw"),
    lambda d: d.update(review={"author": "", "reason": "x", "created": "2026-12-09"}),
]
REFUSED_BY_THE_DOMAIN: list[Callable[[dict[str, Any]], None]] = [
    lambda d: d["fields"][1].update(confidence=0.9),  # manual reading has confidence 1
    lambda d: d["fields"][0]["method"].update(engine=None),  # ocr names its engine
    lambda d: d["fields"][1]["method"].update(engine="tesseract"),  # manual has none
    lambda d: d["fields"][0].update(problem="?"),  # a value has no problem
    lambda d: d["fields"][4].update(problem=None),  # a null value says why
    lambda d: d["fields"][5].update(value=60000.5),  # not a normalized value
    lambda d: d["fields"][4].update(value="12/05/1965", problem=None),
    lambda d: d["fields"].append(copy.deepcopy(d["fields"][0])),  # repeated field
    lambda d: d.update(regions_sha256=None),  # a region needs regions.json
    lambda d: d["fields"][0].update(status="reviewed"),  # no review: all proposed
    lambda d: d.update(parent_sha256=SHA),  # a parent comes with a review
    lambda d: (_review(d), d["fields"][4].update(status="reviewed")),  # reviewed: a value
]


@pytest.mark.parametrize("change", REFUSED_BY_BOTH)
def test_the_schema_and_the_domain_refuse_the_same(change: Callable[[dict], None]) -> None:
    bad = _example()
    change(bad)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, SCHEMA)
    with pytest.raises(hg.GeoreferencingError):
        mg.parse_metadata(bad)


@pytest.mark.parametrize("change", REFUSED_BY_THE_DOMAIN)
def test_the_domain_refuses_what_the_schema_cannot_say(change: Callable[[dict], None]) -> None:
    bad = _example()
    change(bad)
    with pytest.raises(hg.GeoreferencingError):
        mg.parse_metadata(bad)


def test_a_review_may_review_reject_and_repeat_free_text() -> None:
    reviewed = _example()
    _review(reviewed)
    reviewed["fields"][0]["status"] = "reviewed"
    reviewed["fields"][4]["status"] = "rejected"  # unreadable and rejected: fine
    reviewed["fields"] += [mg.entry("free_text", t, 1.0, mg.method("manual"), None) for t in "AB"]
    jsonschema.validate(reviewed, SCHEMA)
    found = mg.parse_metadata(reviewed)
    assert [e.status for e in found.entries][:5] == ["reviewed", *["proposed"] * 3, "rejected"]
