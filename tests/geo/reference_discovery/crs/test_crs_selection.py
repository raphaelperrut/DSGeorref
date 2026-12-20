"""The working CRS of an area, chosen and explained (EPIC-093 Lote 1, ADR-072, REQ-CRS-004)."""

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters import crs_selection as cs
from dsgeorref_geo.contexts.reference_discovery.domain.crs.selection import (
    Candidate,
    SelectionError,
    parse_profile,
    parse_selection,
    select,
)
from pyproj import CRS, Proj

ROOT = Path(__file__).resolve().parents[4]
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/selecao-de-crs"
PROFILE = cs.load_profile(ROOT / "infra/crs-profiles/crs-de-trabalho-0.1.0.json")
AST10 = {"west": -46.5, "south": -16.0, "east": -46.0, "north": -15.5}
WIDE = {"west": -50.0, "south": -20.0, "east": -44.0, "north": -19.0}  # 600 km across zones


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _check(document: dict[str, Any]) -> None:
    jsonschema.validate(document, _json(CONTRACT / "crs-selection.schema.json"))
    assert parse_selection(json.loads(json.dumps(document)), PROFILE) == document


def test_aoi_aware_working_crs_selection_distortion_and_explanation() -> None:
    """REQ-CRS-004 canonical test: the working CRS is chosen for the area, validated against
    its area of use and its distortion, explained, and never EPSG:3857 for being metric."""
    chosen = cs.select_working(AST10, PROFILE)
    assert chosen == _json(CONTRACT / "examples/crs-selection.example.json")
    assert chosen["state"] == "selected" and chosen["working"]["crs"] == "EPSG:31983"
    assert chosen["working"]["axis_order"] == "easting_northing"
    assert chosen["target"] == {"crs": "EPSG:4674", "axis_order": "longitude_latitude",
                                "unit": "degree"}  # fmt: skip
    assert "menor distorção" in chosen["reason"]
    rows = {c["crs"]: c for c in chosen["candidates"]}
    assert rows["EPSG:31983"]["chosen"] and rows["EPSG:31983"]["why_not"] is None
    assert all(not c["chosen"] for k, c in rows.items() if k != "EPSG:31983")
    _check(chosen)
    # the distortion is pyproj's own scale factor over the area
    k = Proj(CRS.from_epsg(31983)).get_factors(-46.5, -16.0).meridional_scale
    assert chosen["working"]["max_distortion_ppm"] >= abs(k - 1) * 1e6 - 1e-3
    # Web Mercator is metric, but never a working CRS
    mercator = cs.select_working(AST10, PROFILE, "EPSG:3857")
    assert mercator["state"] == "refused" and "Web Mercator" in mercator["reason"]
    assert all(c["crs"] != "EPSG:3857" for c in chosen["candidates"])
    # too wide for any zone: refused, with each candidate's reason
    wide = cs.select_working(WIDE, PROFILE)
    assert wide == _json(CONTRACT / "examples/crs-selection-recusada.example.json")
    assert wide["state"] == "refused" and wide["working"] is None
    assert all(c["why_not"] for c in wide["candidates"])
    _check(wide)


@pytest.mark.parametrize(
    ("name", "area", "crs"),
    [
        ("borda das zonas 23 e 24", {"west": -42.3, "south": -10.2, "east": -41.7, "north": -9.8},
         "EPSG:31983"),
        ("Belém, ao sul do Equador", {"west": -48.6, "south": -1.6, "east": -48.3, "north": -1.3},
         "EPSG:31982"),
        ("Boa Vista, ao norte", {"west": -60.8, "south": 2.7, "east": -60.6, "north": 2.9},
         "EPSG:31974"),
        ("Acre, zona 18", {"west": -72.5, "south": -9.5, "east": -72.0, "north": -9.0},
         "EPSG:31978"),
        ("Fernando de Noronha", {"west": -32.5, "south": -3.9, "east": -32.3, "north": -3.8},
         "EPSG:31985"),
    ],
)  # fmt: skip
def test_areas_across_brazil(name: str, area: dict[str, float], crs: str) -> None:
    found = cs.select_working(area, PROFILE)
    assert found["state"] == "selected", (name, found["reason"])
    assert found["working"]["crs"] == crs, name
    assert found["working"]["max_distortion_ppm"] <= PROFILE.max_distortion_ppm
    _check(found)


def test_a_requested_crs_goes_through_the_same_checks() -> None:
    assert cs.select_working(AST10, PROFILE, "EPSG:31983")["state"] == "selected"
    geographic = cs.select_working(AST10, PROFILE, "EPSG:4674")
    assert geographic["state"] == "refused" and "não é projetado em metros" in geographic["reason"]
    far = cs.select_working(AST10, PROFILE, "EPSG:31985")  # zone 25S, 15 degrees away
    assert far["state"] == "refused" and "não cobre" in far["reason"]
    with pytest.raises(SelectionError, match="desconhecido"):
        cs.select_working(AST10, PROFILE, "EPSG:999999")


def test_a_stored_selection_that_does_not_match_is_refused() -> None:
    chosen = cs.select_working(AST10, PROFILE)
    forged = copy.deepcopy(chosen)
    forged["working"]["crs"] = "EPSG:31982"
    with pytest.raises(SelectionError, match="não confere"):
        parse_selection(forged, PROFILE)
    tighter = parse_profile({**_json(ROOT / "infra/crs-profiles/crs-de-trabalho-0.1.0.json"),
                             "max_distortion_ppm": 100})  # fmt: skip
    with pytest.raises(SelectionError, match="não confere"):
        parse_selection(chosen, tighter)


def test_ties_prefer_the_areas_hemisphere_then_the_code() -> None:
    def zone(code: str, side: str) -> Candidate:
        return Candidate(code, code, True, "metre", True, 700.0, side)

    pair = [zone("EPSG:31976", "north"), zone("EPSG:31982", "south")]
    south = {"west": -48.6, "south": -1.6, "east": -48.3, "north": -1.3}
    north = {"west": -48.6, "south": 1.3, "east": -48.3, "north": 1.6}
    assert select(south, pair, PROFILE)["working"]["crs"] == "EPSG:31982"
    assert select(north, pair, PROFILE)["working"]["crs"] == "EPSG:31976"


@pytest.mark.parametrize(
    "change",
    [
        {"family": "wgs84-utm"},
        {"max_distortion_ppm": 0},
        {"area_of_use_margin_deg": 9},
        {"target_crs": "4674"},
        {"schema_version": "0.9.0"},
    ],
)
def test_a_malformed_profile_fails_closed(change: dict[str, Any]) -> None:
    document = {**_json(ROOT / "infra/crs-profiles/crs-de-trabalho-0.1.0.json"), **change}
    with pytest.raises(SelectionError):
        parse_profile(document)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(document, _json(CONTRACT / "crs-selection-profile.schema.json"))


def test_the_profile_example_is_the_official_profile() -> None:
    official = _json(ROOT / "infra/crs-profiles/crs-de-trabalho-0.1.0.json")
    assert _json(CONTRACT / "examples/crs-selection-profile.example.json") == official
    jsonschema.validate(official, _json(CONTRACT / "crs-selection-profile.schema.json"))
