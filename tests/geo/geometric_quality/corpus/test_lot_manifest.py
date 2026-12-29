"""The operational lot (corpus manifest 1.3.0, purpose operational): photos without ground
truth, placed by the operator's hint or through the relative mosaic from an anchor."""

import json
from pathlib import Path

import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_manifest import (
    lot_manifest_file,
)
from dsgeorref_geo.contexts.geometric_quality.domain.corpus import CorpusError
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.invariants import validate
from dsgeorref_geo.contexts.geometric_quality.domain.corpus.manifest import parse
from pyproj import Transformer
from rasterio.transform import from_origin

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SCHEMA = (
    ROOT / "contracts/contexts/geometric_quality/geo/corpus-versionado-estratificado"
    "/corpus-manifest.schema.json"
)
UTM = "EPSG:32722"
HINT = (-49.033, -17.301)


def _scene(path: Path) -> None:
    x, y = Transformer.from_crs("EPSG:4674", UTM, always_xy=True).transform(*HINT)
    profile = {"driver": "GTiff", "width": 400, "height": 400, "count": 1, "dtype": "uint8",
               "crs": UTM, "transform": from_origin(x - 60_000, y + 60_000, 300, 300)}  # fmt: skip
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(np.full((1, 400, 400), 9, np.uint8))


def _photo(path: Path) -> None:
    profile = {"driver": "GTiff", "width": 100, "height": 100, "count": 1, "dtype": "uint8"}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(np.full((1, 100, 100), 7, np.uint8))


@pytest.fixture
def lot(tmp_path: Path) -> Path:
    (tmp_path / "fotos").mkdir()
    (tmp_path / "cbers").mkdir()
    for name in ("AST10_60k_R-39_5534", "AST10_60k_R-39_5535"):
        _photo(tmp_path / "fotos" / f"{name}.tif")
    _scene(tmp_path / "cbers" / "CBERS_4A_WPM_20240905_207_135_L4_BAND0.tif")
    return tmp_path


def _options(lot: Path, **extra: object) -> dict[str, object]:
    return {"root": lot, "references": [lot / "cbers/CBERS_4A_WPM_20240905_207_135_L4_BAND0.tif"],
            "decade": 1960, "out": lot / "rodada/manifesto.json", "lot_id": "piracanjuba",
            **extra}  # fmt: skip


def test_hinted_photos_are_paired_without_ground_truth(lot: Path) -> None:
    hint = [f"AST10_60k_R-39_5534={HINT[0]},{HINT[1]}"]
    report, code = lot_manifest_file([lot / "fotos"], _options(lot, hints=hint))
    assert code == 0 and [p["pair"] for p in report["pairs"]] == ["ast10-60k-r-39-5534-operacional"]
    document = json.loads((lot / "rodada/manifesto.json").read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(document, schema)  # a lot has a single partition, the others are empty
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**document, "purpose": "benchmark"}, schema)
    manifest = validate(parse(document))
    pair = document["pairs"][0]
    assert manifest.purpose == "operational" and "gcp_set_id" not in pair
    assert pair["reference_window"]["crs"] == UTM
    x0, y0, x1, y1 = pair["reference_window"]["bounds"]
    assert round(x1 - x0) == round(y1 - y0) == 22_000
    reference = next(a for a in document["assets"] if a["role"] == "reference")
    assert reference["acquired"] == "2024-09-05" and reference["decade"] == 2020
    # the same positive without ground truth is refused outside an operational lot
    with pytest.raises(CorpusError, match="positivo sem gabarito"):
        validate(parse({**document, "purpose": "benchmark"}))
    with pytest.raises(CorpusError, match="purpose"):
        parse({**document, "schema_version": "1.1.0"})


def test_the_anchor_places_every_photo_of_the_relative_mosaic(lot: Path) -> None:
    x, y = Transformer.from_crs("EPSG:4674", UTM, always_xy=True).transform(*HINT)
    homography = [[2.5, 0.0, x - 125.0], [0.0, -2.5, y + 125.0], [0.0, 0.0, 1.0]]
    candidate = {"status": "estimated", "homography": homography,
                 "target": {"sha256": "a" * 64}, "reference": {"crs": UTM}}  # fmt: skip
    size = {"width": 100, "height": 100}
    mosaic = {
        "photos": [{"name": "AST10_60k_R-39_5534", "sha256": "a" * 64, **size},
                   {"name": "AST10_60k_R-39_5535", "sha256": "b" * 64, **size}],
        "mosaics": [{"state": "built", "to_mosaic": {
            "AST10_60k_R-39_5534": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "AST10_60k_R-39_5535": [[1, 0, 4000], [0, 1, 0], [0, 0, 1]]}}],
    }  # fmt: skip
    (lot / "cand.json").write_text(json.dumps(candidate), encoding="utf-8")
    (lot / "mosaico.json").write_text(json.dumps(mosaic), encoding="utf-8")
    options = _options(lot, anchor="AST10_60k_R-39_5534", anchor_candidate=lot / "cand.json",
                       mosaic=lot / "mosaico.json")  # fmt: skip
    report, code = lot_manifest_file([lot / "fotos"], options)
    assert code == 0 and len(report["pairs"]) == 2
    first, second = report["pairs"]
    assert first["method"] == "relative_mosaic"
    assert abs(first["lon"] - HINT[0]) < 1e-4 and abs(first["lat"] - HINT[1]) < 1e-4
    # 4000 px to the east at 2.5 m = 10 km
    east = Transformer.from_crs("EPSG:4674", UTM, always_xy=True)
    gap = (
        east.transform(second["lon"], second["lat"])[0]
        - east.transform(first["lon"], first["lat"])[0]
    )
    assert abs(gap - 10_000) < 5
    # a photo with no place is never paired; a lot with none is unusable
    assert lot_manifest_file([lot / "fotos"], _options(lot))[1] == 1


def test_an_alternative_reference_pairs_an_operational_photo_without_ground_truth(
    lot: Path,
) -> None:
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.alternative_manifest import (
        Derived,
        Reference,
    )

    hint = [f"AST10_60k_R-39_5534={HINT[0]},{HINT[1]}"]
    assert lot_manifest_file([lot / "fotos"], _options(lot, hints=hint))[1] == 0
    document = json.loads((lot / "rodada/manifesto.json").read_text(encoding="utf-8"))
    derived = Derived(document, lot, "alternativas/tm-1")
    tm = Reference("lt05-221072-19840814", "landsat-tm", "alternativas/tm-1/referencias/tm.tif",
                   "c" * 64, 10, UTM, 30.0, "1984-08-14", (1.0, 2.0, 3.0, 4.0))  # fmt: skip
    derived.add_source("landsat-tm", {"kind": "alternative_historical_satellite",
                                      "provider": "Landsat 5 TM", "custodian": "USGS",
                                      "rights": document["sources"][1]["rights"],
                                      "notes": "teste"})  # fmt: skip
    derived.add_reference(tm)
    new = derived.add_pair(document["pairs"][0], tm)
    pair = next(p for p in derived.document["pairs"] if p["pair_id"] == new)
    assert "gcp_set_id" not in pair and pair["reference_asset_id"] == tm.asset_id
    assert pair["reference_window"]["bounds"] == [1.0, 2.0, 3.0, 4.0]
    assert derived.document["gcp_sets"] == []


def test_the_search_places_the_photos_and_says_how_they_lie(lot: Path) -> None:
    far = {"longitude": HINT[0] + 5, "latitude": HINT[1]}  # no reference reaches it
    photos = [
        {"name": "AST10_60k_R-39_5534", "longitude": HINT[0], "latitude": HINT[1],
         "turn_deg": 172.5},
        {"name": "AST10_60k_R-39_5535", **far},
    ]  # fmt: skip
    (lot / "posicoes.json").write_text(json.dumps({"photos": photos}), encoding="utf-8")
    options = _options(lot, positions=lot / "posicoes.json")
    report, code = lot_manifest_file([lot / "fotos"], options)
    assert code == 0 and [p["method"] for p in report["pairs"]] == ["relative_mosaic"] * 2
    document = json.loads((lot / "rodada/manifesto.json").read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    place = schema["$defs"]["pair"]["properties"]["approximate_location"]
    schema = {**place, "$defs": schema["$defs"]}
    jsonschema.validate(document["pairs"][0]["approximate_location"], schema)
    turned, unknown = validate(parse(document)).pairs
    assert turned.turn_deg == 172.5 and unknown.turn_deg == 0.0
    # a photo the operator places by hand must be under a reference
    hint = [f"AST10_60k_R-39_5535={far['longitude']},{far['latitude']}"]
    report, code = lot_manifest_file([lot / "fotos"], _options(lot, hints=hint))
    assert code == 1 and "nenhuma referência cobre" in report["problems"][0]
    document["pairs"][0]["approximate_location"]["turn_deg"] = 200
    with pytest.raises(CorpusError, match="turn_deg"):
        parse(document)
