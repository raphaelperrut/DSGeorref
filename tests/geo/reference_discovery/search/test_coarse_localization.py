"""EPIC-022 Lote 2: coarse localization on a synthetic sheet, ahead of the prior grid."""

import copy
import dataclasses
import json
import math
from pathlib import Path

import jsonschema
from dsgeorref_geo.contexts.reference_discovery.adapters.searching import search
from dsgeorref_geo.contexts.reference_discovery.domain import search as s

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/busca-provavel"
SCHEMA = json.loads((CONTRACT / "reference-candidate-set.schema.json").read_text(encoding="utf-8"))
PROFILE = json.loads(
    (CONTRACT / "examples/search-profile.example.json").read_text(encoding="utf-8")
)
SHEETS = s.SheetIndex({}, "vazia")


def _profile(**localization) -> s.SearchProfile:
    document = copy.deepcopy(PROFILE)
    matching = document["localization"]["matching_profile"]
    matching["preparation"]["working_gsd_m"] = 6.0  # an 8 km sheet, a 1.5 km photo
    matching["detection"].update(tile_px=1024, tile_overlap_px=32)
    document["window"]["min_size_m"] = 2000.0
    document["localization"].update(localization)
    return s.parse_search_profile(document)


def _request(sheet, *targets: str) -> s.SearchRequest:
    return s.parse_request(
        {
            "schema_version": "1.0.0",
            "request_id": "folha-sintetica",
            "targets": [
                {
                    "target_id": t,
                    "sha256": f"{i + 1}" * 64,
                    "width": 600,
                    "height": 560,
                    "gsd_m": 2.5,
                    "prior": {"kind": "bbox", "crs": "EPSG:32723", "bounds": list(sheet.bounds)},
                }
                for i, t in enumerate(targets)
            ],
            "references": [
                {
                    "asset_id": "ref",
                    "sha256": "f" * 64,
                    "crs": "EPSG:32723",
                    "bounds": list(sheet.bounds),
                    "gsd_m": 2.0,
                    "uses": ["localization", "matching"],
                }
            ],
        }
    )


def _files(sheet) -> dict[str, Path]:
    return {"alvo": sheet.target, "estranho": sheet.stranger, "ref": sheet.reference}


def test_the_coarse_window_leads_and_holds_the_true_centre(sheet) -> None:
    found = search(_request(sheet, "alvo"), _profile(), SHEETS, _files(sheet))
    result = found.targets[0]
    loc = result.localization
    assert loc is not None and loc.inliers >= 8 and result.localization_note == "ref: ok"
    assert math.dist(loc.center, sheet.truth_center) < 2 * loc.uncertainty_m
    first = result.candidates[0]
    assert first.source == "coarse_match" and 0 < first.score < 1 and "inliers" in first.explanation
    x0, y0, x1, y1 = first.bounds
    assert x0 < sheet.truth_center[0] < x1 and y0 < sheet.truth_center[1] < y1
    assert all(c.source == "prior_grid" for c in result.candidates[1:])
    jsonschema.validate(s.candidate_set_document(found), SCHEMA)


def test_a_photo_from_elsewhere_falls_back_to_the_grid_with_a_reason(sheet) -> None:
    result = search(_request(sheet, "estranho"), _profile(), SHEETS, _files(sheet)).targets[0]
    assert result.localization is None
    assert result.localization_note.startswith("ref: ") and result.localization_note != "ref: ok"
    assert result.status == "ranked" and all(c.source == "prior_grid" for c in result.candidates)


def test_an_implausible_scale_is_never_used(sheet) -> None:
    """The photo declared at 6 m instead of 2.5 m: the match would make it 2.4 times
    smaller than its footprint, beyond the 1.5 the profile allows."""
    request = _request(sheet, "alvo")
    wrong = dataclasses.replace(request.targets[0], gsd_m=6.0)
    bad = dataclasses.replace(request, targets=(wrong,))
    result = search(bad, _profile(max_scale_ratio=1.5), SHEETS, _files(sheet)).targets[0]
    assert result.localization is None and "escala implausível" in result.localization_note


def test_without_files_only_the_prior_grid_is_ranked(sheet) -> None:
    result = search(_request(sheet, "alvo"), _profile(), SHEETS).targets[0]
    assert result.localization is None and result.localization_note is None
    assert all(c.source == "prior_grid" for c in result.candidates)


def test_same_inputs_same_ranking(sheet) -> None:
    first = s.candidate_set_document(
        search(_request(sheet, "alvo"), _profile(), SHEETS, _files(sheet))
    )
    again = s.candidate_set_document(
        search(_request(sheet, "alvo"), _profile(), SHEETS, _files(sheet))
    )
    for document in (first, again):
        document["targets"][0]["budget"]["seconds"] = 0.0
    assert first == again
