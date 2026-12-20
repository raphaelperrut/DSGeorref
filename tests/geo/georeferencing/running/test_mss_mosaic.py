"""The Owner's Brazil-wide Landsat MSS mosaic in place of the MSS scenes of the cascade
(20/12/2026): one local scene of the source `landsat-mss-mosaico`, grey already (a one-band
recipe), in a geographic CRS (EPSG:4674). `reference-prepare` cuts the photos' area out of it
and carries it to the UTM zone of the area, so what uses the reference measures it in metres;
with the bridge it is compared with the CBERS-4A first, as every alternative source (D21).

The mosaic is the pair's synthetic world on SIRGAS 2000 geographic coordinates, so the photo
matched against the prepared part lands on the ground truth."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import pyproj
import pytest
import rasterio
from conftest import build_corpus, matching_profile, run
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import alternative_references as ar
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.preparing import (
    working_crs,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import (
    Scene,
    SceneError,
    parse_source_profile,
    result_document,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.catalogues import parse_catalogues
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.recipes import parse_recipes
from rasterio.warp import Resampling, calculate_default_transform, reproject

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
SEARCH = ROOT / "contracts/contexts/reference_discovery/geo/busca-espacotemporal"
PROFILE = ROOT / "infra/discovery-profiles/busca-espacotemporal-0.4.0.json"
RECIPES = ROOT / "infra/discovery-profiles/receitas-de-referencia-0.3.0.json"
CATALOGUES = ROOT / "infra/sources/busca-de-cenas/catalogos-de-cenas.json"
OFFICIAL_SGV = ROOT / "infra/quality-profiles/official/profiles/sgv-aerofoto-historica@0.3.0.json"
SOURCE = "landsat-mss-mosaico"
MOSAIC = "Mosaico_Landsat_MSS_Brasil_Cinza_8bits_Equalizado_EPSG4674.tif"
TARGET = "faixa-a-alvo-1"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _mosaic(folder: Path, reference: Path) -> Path:
    """The world on EPSG:4674, uint8, 0 = no data, with its local index."""
    folder.mkdir()
    path = folder / MOSAIC
    with rasterio.open(reference) as src:
        world = src.read(1).astype(np.float64)
        low, high = np.percentile(world, [1, 99])
        grey = (np.clip((world - low) / (high - low), 0, 1) * 254 + 1).astype(np.uint8)
        transform, width, height = calculate_default_transform(
            src.crs, "EPSG:4674", src.width, src.height, *src.bounds
        )
        out = np.zeros((height, width), np.uint8)
        reproject(source=grey, destination=out, src_transform=src.transform, src_crs=src.crs,
                  dst_transform=transform, dst_crs="EPSG:4674", dst_nodata=0,
                  resampling=Resampling.bilinear)  # fmt: skip
    grid = {"width": width, "height": height, "crs": "EPSG:4674", "transform": transform}
    with rasterio.open(path, "w", driver="GTiff", count=1, dtype="uint8", nodata=0, **grid) as dst:
        dst.write(out, 1)
    index = {"schema_version": "1.0.0", "source_id": SOURCE, "scenes": [
        {"scene_id": "mosaico-mss-brasil", "file": MOSAIC, "datetime": "1975-01-01",
         "cloud": None}]}  # fmt: skip
    (folder / "dsgeorref-scenes.json").write_text(json.dumps(index), encoding="utf-8")
    return path


def _search(tmp_path: Path, pair: Any, mosaic: Path, inset: float) -> tuple[Path, Path]:
    """A search where only the mosaic is found, at its step (the last one)."""
    w, s, e, n = pair.bounds
    to = pyproj.Transformer.from_crs("EPSG:32723", "EPSG:4326", always_xy=True)
    area = [round(v, 6) for v in to.transform_bounds(w + inset, s + inset, e - inset, n - inset)]
    request = {
        "schema_version": "1.0.0",
        "lot_id": "lote-teste",
        "epoch": [1964, 1967],
        "photos": [{"photo_id": TARGET, "area": {"kind": "bbox", "bounds": area},
                    "uncertainty_m": 100.0, "exclude_sources": []}],
    }  # fmt: skip
    with rasterio.open(mosaic) as src:
        x0, y0, x1, y1 = src.bounds
    ring = ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))
    scene = Scene("mosaico-mss-brasil", SOURCE, "1975-01-01", None, ring, str(mosaic),
                  mosaic.stat().st_size, "available")  # fmt: skip

    def fetch(source: Any, *_: Any) -> list[Scene]:
        return [scene] if source.source_id == SOURCE else []

    head = {"search_id": "busca-teste", "created_at": "2026-12-20T00:00:00+00:00"}
    document = result_document(head, request, _load(PROFILE), fetch)
    folder = tmp_path / "busca"
    folder.mkdir()
    (folder / "reference-search.json").write_text(json.dumps(document), encoding="utf-8")
    path = tmp_path / "pedido.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    return folder, path


def _prepare(tmp_path: Path, pair: Any, bridge: bool) -> tuple[dict[str, Any], Path, Path]:
    manifest, root = build_corpus(tmp_path, pair)
    mosaic = _mosaic(tmp_path / "landsat_mss_brasil", pair.reference)
    search, request = _search(tmp_path, pair, mosaic, inset=400.0)
    options: dict[str, Any] = {
        "request": str(request), "profile": str(PROFILE), "manifest": str(manifest),
        "recipes": str(RECIPES), "out": str(root / "alternativas" / "busca-teste"),
        "root": root, "no_bridge": not bridge,
    }  # fmt: skip
    if bridge:
        options |= {"bridge_profile": str(matching_profile(tmp_path)),
                    "sgv_profile": str(OFFICIAL_SGV)}  # fmt: skip
    report, code = ar.prepare_file(search, options)
    assert code == ar.OK, report
    return report, root, Path(options["out"])


def _rmse(tmp_path: Path, root: Path, out: Path, pair_id: str) -> float:
    candidates = tmp_path / "candidatos"
    args = [str(out / "manifest.json"), "--profile", str(matching_profile(tmp_path))]
    code, _ = run(*args, "--out", str(candidates), "--root", str(root), "--pair", pair_id)
    assert code == 0
    args = [str(out / "manifest.json"), "--candidates", str(candidates), "--root", str(root)]
    _, evaluated = run(*args, command="georef-evaluate")
    row = next(p for p in evaluated["pairs"] if p["pair_id"] == pair_id)
    return float(row["rmse_m"])


def test_the_mosaic_source_stands_in_for_the_mss_scenes_of_the_cascade() -> None:
    profile = _load(PROFILE)
    jsonschema.validate(profile, _load(SEARCH / "source-search-profile.schema.json"))
    parsed = parse_source_profile(profile)
    assert parsed.steps[-1].sources == (SOURCE,)  # the last step: the mosaic, not the scenes
    assert all("landsat-mss" not in step.sources for step in parsed.steps)
    catalogues = _load(CATALOGUES)
    jsonschema.validate(catalogues, _load(SEARCH / "scene-catalogues.schema.json"))
    assert parse_catalogues(catalogues, parsed)[SOURCE].kind == "none"  # a local folder only
    recipes = _load(RECIPES)
    jsonschema.validate(recipes, _load(SEARCH / "reference-recipes.schema.json"))
    recipe = parse_recipes(recipes).recipes[SOURCE]
    assert [(b.weight, b.band) for b in recipe.bands] == [(1.0, 1)]  # grey already
    assert recipe.bridge_buffer_m == 1000.0


def test_the_working_crs_of_an_area_is_chosen_by_the_crs_selection() -> None:
    """EPIC-093 (ADR-072, D5): SIRGAS 2000 / UTM, the least distorted zone, explained."""
    crs, selection = working_crs((-47.9, -15.8, -47.8, -15.7))  # Brasília
    assert crs.to_epsg() == 31983 and selection["state"] == "selected"
    assert working_crs((-60.1, 2.7, -60.0, 2.9))[0].to_epsg() == 31974  # Boa Vista, north
    with pytest.raises(SceneError, match="nenhum CRS de trabalho"):
        working_crs((-50.0, -20.0, -44.0, -19.0))  # 600 km across zones


@pytest.mark.parametrize("bridge", [False, True])
def test_the_mosaic_part_is_carried_to_utm_and_matched(
    tmp_path: Path, pair: Any, bridge: bool
) -> None:
    report, root, out = _prepare(tmp_path, pair, bridge)
    (made,) = report["prepared"]
    assert made["source_id"] == SOURCE and made["crs"] == "EPSG:31983"  # not EPSG:4674
    assert made["gsd_m"] == pytest.approx(2.0, rel=0.1)  # metres, not degrees
    assert made["coverage"][TARGET] >= 0.95
    selections = list(Path(root).rglob("*.crs-selection.json"))  # why SIRGAS 2000 / UTM 23S
    assert selections and all(json.loads(s.read_text())["working"]["crs"] == "EPSG:31983"
                              for s in selections)  # fmt: skip
    if bridge:
        assert made["bridge"]["verdict"] == "accepted" and made["bridge"]["applied"] is False
    (pair_id,) = report["pairs"]
    assert _rmse(tmp_path, root, out, pair_id) < 10.0
