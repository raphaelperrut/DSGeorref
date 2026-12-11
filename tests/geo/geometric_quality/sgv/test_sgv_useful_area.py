"""EPIC-050 Lote 4: SGVProfile 2.1.0, the useful area measured on the analysis mask's
terrain (decision of the Owner in EPIC-045), never silently on the band instead."""

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from dsgeorref_geo.contexts.geometric_quality.domain import sgv
from dsgeorref_geo.contexts.geometric_quality.domain.sgv.calibration import thresholds
from test_sgv_decision import GSD, SIZE, UTM, candidate

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SGV = ROOT / "contracts/contexts/geometric_quality/geo/strong-geometric-verifier"
SCHEMA = json.loads((SGV / "sgv-profile.schema.json").read_text(encoding="utf-8"))
BAND_DOC = json.loads((SGV / "examples/sgv-profile.example.json").read_text(encoding="utf-8"))
MASK_DOC = json.loads(
    (SGV / "examples/sgv-profile-mascara.example.json").read_text(encoding="utf-8")
)
BAND, MASK = sgv.parse_sgv_profile(BAND_DOC), sgv.parse_sgv_profile(MASK_DOC)
WIDTH, HEIGHT = SIZE


def test_both_versions_fit_the_contract() -> None:
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    for document in (BAND_DOC, MASK_DOC):
        jsonschema.validate(document, SCHEMA)
    assert BAND.useful_area == "border_band" and MASK.useful_area == "analysis_mask"
    assert BAND.sha256 != MASK.sha256
    assert "useful_area" not in thresholds(BAND)["measurement"]  # old reports unchanged
    assert thresholds(MASK)["measurement"]["useful_area"] == "analysis_mask"


@pytest.mark.parametrize(
    ("version", "area", "message"),
    [
        ("2.0.0", "analysis_mask", "chaves devem ser exatamente"),  # 2.0.0 has no such key
        ("2.1.0", None, "chaves devem ser exatamente"),  # 2.1.0 always says which area
        ("2.1.0", "whole_photo", "useful_area deve ser"),
    ],
)
def test_the_area_is_declared_by_version(version: str, area: str | None, message: str) -> None:
    document = copy.deepcopy(MASK_DOC)
    document["schema_version"] = version
    if area is None:
        del document["measurement"]["useful_area"]
    else:
        document["measurement"]["useful_area"] = area
    with pytest.raises(sgv.SgvError, match=message):
        sgv.parse_sgv_profile(document)


def test_a_mask_profile_never_falls_back_to_the_band() -> None:
    with pytest.raises(sgv.SgvError, match="falta a da foto"):
        sgv.verify(candidate(), MASK, GSD, UTM)
    with pytest.raises(sgv.SgvError, match="fora da foto"):
        sgv.verify(candidate(), MASK, GSD, UTM, None, (0.0, 0.0, WIDTH + 10.0, HEIGHT))


def test_the_terrain_is_what_gets_measured() -> None:
    """The terrain box of the whole photo measures like a band of zero; a terrain that
    half as large is measured differently; the digest names the terrain."""
    whole = sgv.verify(candidate(), MASK, GSD, UTM, None, (0.0, 0.0, WIDTH, HEIGHT))
    zero = copy.deepcopy(BAND_DOC)
    zero["measurement"]["useful_area_border_ratio"] = 0
    band = sgv.verify(candidate(), sgv.parse_sgv_profile(zero), GSD, UTM)
    assert whole.metrics == band.metrics and whole.verdict == band.verdict
    half = sgv.verify(candidate(), MASK, GSD, UTM, None, (0.0, 0.0, WIDTH / 2, HEIGHT))
    assert half.metrics != whole.metrics  # coverage and Jacobian sampled on another area
    assert half.evidence_digest != whole.evidence_digest
    same = sgv.verify(candidate(), MASK, GSD, UTM, None, (0.0, 0.0, WIDTH, HEIGHT))
    assert same.evidence_digest == whole.evidence_digest  # reproducible


def test_a_clone_cannot_change_the_useful_area() -> None:
    child = copy.deepcopy(BAND_DOC)
    child["schema_version"] = "2.1.0"
    child["measurement"]["useful_area"] = "analysis_mask"
    child["profile_id"] = "sgv-clone-mascara"
    child["lineage"] = {
        "origin": "custom",
        "parent": {
            "profile_id": BAND.profile_id,
            "profile_version": BAND.profile_version,
            "sha256": BAND.sha256,
        },
        "author": "raphaelperrut",
        "created": "2026-12-10",
        "justification": "clone que tenta mudar a área útil",
    }
    violations = sgv.clone_violations(sgv.parse_sgv_profile(child), BAND)
    assert "o clone não pode mudar medição" in violations
