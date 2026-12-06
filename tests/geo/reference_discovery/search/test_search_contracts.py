"""EPIC-022 Lote 1: sheets, request, profile, windows and the candidate set."""

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.searching import search
from dsgeorref_geo.contexts.reference_discovery.adapters.sheet_table import (
    load_sheet_table,
    national_sheet_table,
)
from dsgeorref_geo.contexts.reference_discovery.domain import search as s

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/busca-provavel"
Doc = dict[str, Any]


def _json(name: str) -> Doc:
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


REQUEST, PROFILE = (
    _json("examples/search-request.example.json"),
    _json("examples/search-profile.example.json"),
)
CANDIDATES = _json("examples/reference-candidate-set.example.json")
SHEETS = s.SheetIndex({"1991": "SD-23-V-C-I"}, "exemplo")


@pytest.mark.parametrize(
    ("code", "bounds"),
    [
        ("SD-23", (-48.0, -16.0, -42.0, -12.0)),
        ("SD-23-V-C-I", (-48.0, -13.5, -47.5, -13.0)),  # MI 1991, as in mi_1991.gpkg
        ("sa.23-v-a-iv", (-48.0, -1.0, -47.5, -0.5)),  # dots and case, as in mi_projeto.gpkg
        ("SD23-V-C-I", (-48.0, -13.5, -47.5, -13.0)),
        ("NA-22-Y-D-III-4-SE", (-51.125, 0.5, -51.0, 0.625)),  # northern, down to 1:25k
    ],
)
def test_inom_sheets_are_computed_exactly(code: str, bounds: tuple) -> None:
    assert s.inom_bounds(code) == pytest.approx(bounds)


@pytest.mark.parametrize(
    "code", ["", "SD", "SW-23", "SD-61", "SD-23-Q", "SD-23-V-C-VII", "SD-23-V-C-I-1-NO-1"]
)
def test_bad_inom_codes_are_refused(code: str) -> None:
    with pytest.raises(s.SearchError):
        s.inom_bounds(code)


def test_mi_goes_through_the_table_only(tmp_path: Path) -> None:
    table = tmp_path / "mi.csv"
    table.write_text("mi,inom\n1991,SD-23-V-C-I\n0337,SA.23-V-A-IV\n", encoding="utf-8")
    sheets = load_sheet_table(table, "teste")
    assert sheets.bounds("MI", "1991") == s.inom_bounds("SD-23-V-C-I")
    assert sheets.bounds("MI", "337") == sheets.bounds("MI", "0337")
    with pytest.raises(s.SearchError, match="não está na tabela"):
        sheets.bounds("MI", "2000")
    for bad in (
        "mi,inom\n1991,XX-99\n",
        "mi,inom\n1,SD-23\n1,SD-24\n",
        "mi,folha\n1,SD-23\n",
        "mi,inom\n",
    ):
        table.write_text(bad, encoding="utf-8")
        with pytest.raises(s.SearchError):
            load_sheet_table(table, "teste")


def test_examples_follow_their_schemas_and_the_domain() -> None:
    for schema, example in (
        ("search-request.schema.json", REQUEST),
        ("search-profile.schema.json", PROFILE),
        ("reference-candidate-set.schema.json", CANDIDATES),
    ):
        document = _json(schema)
        jsonschema.Draft202012Validator.check_schema(document)
        jsonschema.validate(example, document)
    profile = s.parse_search_profile(PROFILE)
    assert profile.provisional and profile.matching_profile["schema_version"] == "1.0.0"
    found = s.parse_candidate_set(CANDIDATES)
    assert found.profile == (profile.profile_id, profile.profile_version, profile.sha256)
    assert s.candidate_set_document(found) == CANDIDATES


def _set(path: str, value: Any) -> Callable[[Doc], None]:
    def change(document: Doc) -> None:
        *keys, last = path.split(".")
        node: Any = document
        for key in keys:
            node = node[int(key)] if key.isdigit() else node[key]
        node[int(last) if last.isdigit() else last] = value

    return change


BAD_REQUESTS = {
    "version": _set("schema_version", "2.0.0"),
    "prior_kind": _set("targets.0.prior", {"kind": "estado", "code": "GO"}),
    "system": _set("targets.0.prior.system", "UTM"),
    "point_without_radius": _set(
        "targets.2.prior", {"kind": "point", "crs": "EPSG:4674", "x": -47.0, "y": -13.0}
    ),
    "zero_radius": _set("targets.2.prior.uncertainty_m", 0),
    "bbox_inverted": _set(
        "targets.1.prior", {"kind": "bbox", "crs": "EPSG:4674", "bounds": [-47, -13, -48, -12]}
    ),
    "crs": _set("references.0.crs", "UTM23S"),
    "uses": _set("references.0.uses", ["download"]),
    "repeated_target": _set("targets.1.target_id", "ast10-03706"),
    "gsd_zero": _set("targets.0.gsd_m", 0),
}


@pytest.mark.parametrize("case", sorted(BAD_REQUESTS))
def test_malformed_requests_fail_closed(case: str) -> None:
    document = copy.deepcopy(REQUEST)
    BAD_REQUESTS[case](document)
    with pytest.raises(s.SearchError):
        s.parse_request(document)
    if case not in ("bbox_inverted", "repeated_target"):  # the schema cannot compare values
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(document, _json("search-request.schema.json"))


def test_each_prior_becomes_explained_windows_or_a_coded_refusal() -> None:
    found = search(s.parse_request(REQUEST), s.parse_search_profile(PROFILE), SHEETS)
    by = {t.target_id: t for t in found.targets}
    mi, inom = by["ast10-03706"], by["ast10-8142"]
    assert [c.bounds for c in mi.candidates] == [c.bounds for c in inom.candidates]  # MI 1991
    assert mi.status == "ranked" and not mi.truncated and len(mi.candidates) == 42
    assert all(c.source == "prior_grid" and c.score == 0.0 for c in mi.candidates)
    assert "folha MI 1991" in mi.candidates[0].explanation
    distances = [float(c.explanation.split(" a ")[1].split(" km")[0]) for c in mi.candidates]
    assert distances == sorted(distances)  # centre outwards
    point = by["ast10-11792"]
    assert (
        len(point.candidates) == 1 and "raio de incerteza 5000 m" in point.candidates[0].explanation
    )
    assert by["foto-sem-local"].refusal[0] == "unknown_prior_unsupported"


def test_window_side_covers_the_footprint_and_the_uncertainty() -> None:
    profile = s.parse_search_profile(PROFILE)
    target = s.parse_request(REQUEST).targets[2]
    size = s.side(target, profile)
    assert size == pytest.approx(1.6 * 5400 * 2.54)
    w = s.around((200000.0, 8500000.0), size, 5000.0)
    assert w.bounds[2] - w.bounds[0] == pytest.approx(size + 10000.0)


def test_grid_covers_the_whole_area_and_honours_the_budget() -> None:
    area = (0.0, 0.0, 50000.0, 30000.0)
    windows = s.grid(area, 20000.0, 0.5)
    assert min(w.bounds[0] for w in windows) == 0.0 and max(w.bounds[2] for w in windows) == 50000.0
    assert min(w.bounds[1] for w in windows) == 0.0 and max(w.bounds[3] for w in windows) == 30000.0
    tight = copy.deepcopy(PROFILE)
    tight["budget"]["max_windows_per_target"] = 5
    found = search(s.parse_request(REQUEST), s.parse_search_profile(tight), SHEETS)
    first = found.targets[0]
    assert first.truncated and len(first.candidates) == 5


def test_sheet_missing_and_no_overlap_are_refused() -> None:
    request = copy.deepcopy(REQUEST)
    request["targets"][0]["prior"]["code"] = "9999"
    request["targets"][1]["prior"]["code"] = "SA-23-V-A-IV"  # far north of the reference
    found = search(s.parse_request(request), s.parse_search_profile(PROFILE), SHEETS)
    assert found.targets[0].refusal[0] == "sheet_not_found"
    assert found.targets[1].refusal[0] == "no_reference_overlap"


BAD_SETS = {
    "rank_gap": _set("targets.0.candidates.1.rank", 3),
    "score_above_one": _set("targets.0.candidates.0.score", 1.5),
    "ranked_without_candidates": _set("targets.0.candidates", []),
    "refused_without_code": _set("targets.3.refusal", None),
    "unknown_code": _set("targets.3.refusal.code", "fallback"),
    "source": _set("targets.0.candidates.0.source", "ai_guess"),
}


@pytest.mark.parametrize("case", sorted(BAD_SETS))
def test_malformed_candidate_sets_fail_closed(case: str) -> None:
    document = copy.deepcopy(CANDIDATES)
    BAD_SETS[case](document)
    with pytest.raises(s.SearchError):
        s.parse_candidate_set(document)


def test_the_national_table_covers_brazil() -> None:
    sheets = national_sheet_table()
    assert len(sheets.mi_to_inom) == 3057
    assert sheets.bounds("MI", "1991") == s.inom_bounds("SD-23-V-C-I")  # the AST-10 sheet
    assert sheets.bounds("MI", "0001") == s.inom_bounds("NB-20-Z-B-V")
    assert sheets.bounds("MI", "2815a") == sheets.bounds("MI", "2815A")
