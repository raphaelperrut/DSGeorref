"""EPIC-063 Lote 1 (ADR-070, ADR-041, ADR-048): typed, versioned GCPs and their coordinate
spaces (REQ-CRS-001)."""

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.georeferencing.adapters import control_points as cpa
from dsgeorref_geo.contexts.georeferencing.domain import control_points as cp
from dsgeorref_geo.contexts.reference_discovery.domain.search.fields import digest

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
HOMOGRAPHY = ROOT / "contracts/contexts/georeferencing/geo/correspondencias-e-homografia/examples"
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/pontos-de-controle"
WHEN = "2026-12-20T12:00:00-03:00"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _inputs() -> tuple[dict[str, Any], dict[str, Any]]:
    selection = _load(HOMOGRAPHY / "gcp-selection.example.json")
    candidate = _load(HOMOGRAPHY / "homography-candidate.example.json")
    return selection, candidate


def first(target: str = cpa.DEFAULT_TARGET) -> dict[str, Any]:
    """Version 1 of the example pair, at a fixed time (the contract's example)."""
    selection, candidate = _inputs()
    shas = {"candidate": digest(candidate), "selection": digest(selection)}
    document = cpa.build(selection, candidate, shas, target, "raphaelperrut")
    return document | {"created_at": WHEN}


def _second(changes: list[dict[str, Any]], earlier: dict[str, Any] | None = None) -> Any:
    earlier = earlier or first()
    head = {"created_at": WHEN, "created_by": "raphaelperrut",
            "provenance": earlier["provenance"] | {"origin": "operator_import"}}  # fmt: skip
    project, _ = cpa.projector(cp.parse_control_points(earlier).spaces)
    return cp.next_version(earlier, changes, head, project, digest(earlier))


def _ids(document: dict[str, Any], state: str, origin: str = "automatic") -> list[str]:
    return [p["point_id"] for p in document["points"]
            if p["state"] == state and p["origin"] == origin]  # fmt: skip


def _edited() -> dict[str, Any]:
    v1 = first()
    used, discarded = _ids(v1, "used"), _ids(v1, "discarded")
    moved = next(p for p in v1["points"] if p["point_id"] == used[0])
    (px, py), (rx, ry) = moved["pixel"], moved["reference"]
    return _second([
        {"change": "moved", "point_id": used[0], "pixel": [px + 3, py], "reference": [rx + 6, ry]},
        {"change": "rejected", "point_id": used[1], "reason": "ponto numa sombra"},
        {"change": "reinstated", "point_id": discarded[0]},
        {"change": "added", "pixel": [1000.0, 1000.0], "reference": [201000.0, 8531000.0]},
    ])  # fmt: skip


def _comparable(document: dict[str, Any]) -> dict[str, Any]:
    """The example as any machine writes it: the pyproj operation text and the last digits of
    a derived coordinate depend on the PROJ build (the CI's is not this one), and so does the
    SHA-256 of the earlier version (check_versions checks the link)."""
    document = copy.deepcopy(document)
    document["previous_sha256"] = None  # the SHA-256 of a version with those digits
    for step in document["transforms"]:
        step.pop("operation", None)
    for point in document["points"]:
        for name in cp.DERIVED:
            point[name] = [round(v, 6) for v in point[name]]
    return document


def test_the_contract_and_its_example() -> None:
    document = first()
    jsonschema.validate(document, _load(CONTRACT / "ground-control-points.schema.json"))
    jsonschema.validate(_edited(), _load(CONTRACT / "ground-control-points.schema.json"))
    stored = _load(CONTRACT / "examples/ground-control-points.example.json")
    assert _comparable(stored) == _comparable(document)
    stored = _load(CONTRACT / "examples/ground-control-points-v2.example.json")
    assert _comparable(stored) == _comparable(_edited())
    selection, _ = _inputs()
    summary = document["summary"]
    assert summary["used"] == selection["summary"]["used"]
    assert summary["by_reason"] == selection["summary"]["discarded"]
    assert summary["points"] == selection["summary"]["correspondences"]


def test_a_point_matched_twice_is_one_point() -> None:
    """SIFT gives a place with two orientations two features (EPIC-101, ADR-075 D17)."""
    selection, candidate = _inputs()
    twice = copy.deepcopy(selection)
    for column in ("target_px", "reference_xy", "residual_m"):
        twice["discarded"][column].append(selection["used"][column][0])
    twice["discarded"]["reason"].append(selection["discarded"]["reason"][0])
    shas = {"candidate": digest(candidate), "selection": digest(twice)}
    made = cpa.build(twice, candidate, shas, cpa.DEFAULT_TARGET, "raphaelperrut")
    assert made["points"] == first()["points"]


def test_pixel_reference_target_discovery_coordinate_roundtrip() -> None:
    """REQ-CRS-001: pixel (origin), the working metric CRS of the reference, the product's
    target CRS, WGS 84 for discovery and EPSG:3857 for display are kept apart, each with its
    CRS, axis order and unit; the chain is recorded; and every step comes back."""
    _, candidate = _inputs()
    for target in (cpa.DEFAULT_TARGET, "EPSG:31983"):  # SIRGAS 2000 geographic, and UTM 23S
        document = first(target)
        spaces = document["spaces"]
        assert spaces["pixel"] | {} == {"crs": None, "axis_order": "column_row", "unit": "pixel",
                                        "convention": "target_pixel_corner_origin",
                                        "width": 2000, "height": 2000}  # fmt: skip
        assert spaces["reference"] == {"crs": "EPSG:32723", "axis_order": "easting_northing",
                                       "unit": "metre"}  # fmt: skip
        assert spaces["discovery"]["axis_order"] == "longitude_latitude"
        assert [(t["from"], t["to"], t["method"]) for t in document["transforms"]] == [
            ("pixel", "reference", "homography"), ("reference", "target", "pyproj"),
            ("reference", "discovery", "pyproj"), ("reference", "display", "pyproj")]  # fmt: skip
        errors = cpa.roundtrip(document, candidate["homography"])
        unit = 1e-9 if spaces["target"]["unit"] == "degree" else 1e-6
        assert errors["target"] <= unit and errors["discovery"] <= 1e-9
        assert errors["display"] <= 1e-6
        assert all(errors[f"{n}_back_m"] <= 1e-6 for n in cp.DERIVED)
        assert errors["pixel_back_px"] <= 1e-6
        lon, lat = document["points"][0]["discovery"]
        assert -48 < lon < -42 and -24 < lat < -10  # UTM 23S, longitude first
    tampered = first()
    tampered["points"][0]["discovery"][0] += 1e-4
    assert cpa.roundtrip(tampered, candidate["homography"])["discovery"] > 1e-5


@pytest.mark.parametrize("crs", ["EPSG:4326", "EPSG:9999999", "nada"])
def test_the_working_space_is_a_known_metric_crs(crs: str) -> None:
    selection, candidate = _inputs()
    candidate["reference"]["crs"] = crs
    with pytest.raises(Exception):  # noqa: B017 - CRSError or ControlPointError
        cpa.build(selection, candidate, {"candidate": "a" * 64, "selection": "b" * 64},
                  cpa.DEFAULT_TARGET, "raphaelperrut")  # fmt: skip


def test_a_new_version_records_each_change() -> None:
    """ADR-070 D2, D3: the operator's changes make version 2; no point leaves; ids stay."""
    v1, v2 = first(), _edited()
    by_change = cp.check_versions(v1, v2, digest(v1))
    assert {k: len(v) for k, v in by_change.items()} == {"moved": 1, "rejected": 1,
                                                         "reinstated": 1, "added": 1}  # fmt: skip
    assert v2["version"] == 2 and v2["previous_sha256"] == digest(v1)
    assert {p["point_id"] for p in v1["points"]} < {p["point_id"] for p in v2["points"]}
    (added,) = [p for p in v2["points"] if p["origin"] == "operator"]
    assert added["history"] == [{"version": 2, "change": "added"}] and added["state"] == "used"
    withdrawn = _second([{"change": "withdrawn", "point_id": added["point_id"]}], v2)
    assert cp.check_versions(v2, withdrawn, digest(v2)) == {"withdrawn": [added["point_id"]]}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"change": "withdrawn"}, "só ponto do operador"),
        ({"change": "rejected"}, "exige o motivo"),
        ({"change": "reinstated"}, "não vale de used"),
        ({"change": "discarded"}, "não vale"),
        ({"change": "moved", "point_id": "gcp-0000000000000000"}, "desconhecido"),
    ],
)
def test_a_change_that_the_lifecycle_does_not_allow_is_refused(
    change: dict[str, Any], message: str
) -> None:
    v1 = first()
    change = {"point_id": _ids(v1, "used")[0]} | change
    with pytest.raises(cp.ControlPointError, match=message):
        _second([change], v1)


def _counts(document: dict[str, Any]) -> dict[str, Any]:
    points = document["points"]
    reasons = [p["reason"] for p in points if p["state"] == "discarded"]
    return {"points": len(points), **{s: sum(p["state"] == s for p in points) for s in cp.STATES},
            "operator": sum(p["origin"] == "operator" for p in points),
            "by_reason": {r: reasons.count(r) for r in cp.SELECTION_REASONS}}  # fmt: skip


def test_a_later_version_that_breaks_the_rule_is_refused() -> None:
    v1 = first()
    v2 = _edited()
    cases = []
    gone = copy.deepcopy(v2)
    gone["points"] = gone["points"][1:]
    gone["summary"] = _counts(gone)
    cases.append((gone, "sumiram"))
    silent = copy.deepcopy(v2)
    point = next(
        p for p in silent["points"] if p["history"] == [{"version": 1, "change": "selected"}]
    )
    point["pixel"] = [point["pixel"][0] + 1, point["pixel"][1]]
    cases.append((silent, "sem registrar"))
    other = copy.deepcopy(v2)
    other["transforms"][0]["candidate_sha256"] = "c" * 64
    cases.append((other, "candidato"))
    for later, message in cases:
        with pytest.raises(cp.ControlPointError, match=message):
            cp.check_versions(v1, later, digest(v1))
    with pytest.raises(cp.ControlPointError, match="não segue"):
        cp.check_versions(v1, v2, "0" * 64)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda d: d["points"].append(copy.deepcopy(d["points"][0])), "repetido"),
        (lambda d: d["summary"].update(used=0), "summary"),
        (lambda d: d["spaces"]["discovery"].update(crs="EPSG:4674"), "EPSG:4326"),
        (
            lambda d: d["spaces"]["reference"].update(
                axis_order="longitude_latitude", unit="degree"
            ),
            "métrico",
        ),
        (lambda d: d["transforms"].pop(), "transforms"),
        (lambda d: d["points"][0].update(reason="cell_quota"), "sem motivo"),
        (lambda d: d.update(previous_sha256="a" * 64), "previous_sha256"),
        (lambda d: d["points"][0].update(pixel=[1.0]), "pixel"),
    ],
)
def test_a_document_that_cannot_be_trusted_is_refused(edit: Any, message: str) -> None:
    document = first()
    edit(document)
    with pytest.raises(cp.ControlPointError, match=message):
        cp.parse_control_points(document)
