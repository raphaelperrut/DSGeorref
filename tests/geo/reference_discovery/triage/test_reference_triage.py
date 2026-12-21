"""EPIC-098 Lote 3 (ADR-073 D5): the national triage of a relative mosaic, sheet by sheet.

A synthetic "Brazil" of 3 x 3 MI sheets (0.5 degree each) with a textured coarse and fine
mosaic in EPSG:4674; the relative mosaic is a rotated, rescaled cut of the centre sheet.
The triage must rank that sheet first, write the candidates and footprints, reuse its cache
and refuse what breaks the contract.
"""

import json
import math
import sqlite3
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.reference_discovery.adapters.geopackage import (
    Layer,
    write_geopackage,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.triage import SHEETS, read_sheets
from dsgeorref_geo.contexts.reference_discovery.adapters.triage_command import triage_file
from dsgeorref_geo.contexts.reference_discovery.domain.triage import (
    TriageError,
    kept,
    parse_profile,
    ranked,
    truth_positions,
)
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[4]
OFFICIAL = ROOT / "infra/triage-profiles/triagem-nacional-0.1.0.json"
WEST, NORTH, SIDE = -48.0, -14.5, 0.5
M_LAT, M_LON = 110_574.0, 111_320.0


def _texture(size: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = np.zeros((size, size), np.float64)
    for blur in (3, 9, 27):
        noise = rng.random((size, size))
        image += cv2.GaussianBlur(noise, (0, 0), blur) * blur
    image = (image - image.min()) / (image.max() - image.min())
    return (30 + image * 220).astype(np.uint8)


def _national(path: Path, degrees: float, base: np.ndarray) -> None:
    size = round(3 * SIDE / degrees)
    image = cv2.resize(base, (size, size), interpolation=cv2.INTER_AREA)
    profile = {"driver": "GTiff", "width": size, "height": size, "count": 1, "dtype": "uint8",
               "crs": "EPSG:4674", "transform": from_origin(WEST, NORTH, degrees, degrees),
               "nodata": 0}  # fmt: skip
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(image, 1)


def _sheets(path: Path) -> None:
    features = []
    for k in range(9):
        row, col = divmod(k, 3)
        west, north = WEST + col * SIDE, NORTH - row * SIDE
        ring = ((west, north - SIDE), (west + SIDE, north - SIDE), (west + SIDE, north),
                (west, north), (west, north - SIDE))  # fmt: skip
        features.append((ring, {"inom": f"SX-99-{k}", "mi": f"T{k + 1}"}))
    write_geopackage(
        path, 4674, [Layer("mi", "POLYGON", (("inom", str), ("mi", str)), tuple(features))]
    )


def _relative_mosaic(folder: Path, fine: Path) -> Path:
    """A cut of the centre sheet (T5), 15 x 20 km at 20 m, rotated 30 degrees."""
    gsd, angle = 20.0, math.radians(30)
    lon0, lat0 = WEST + 1.5 * SIDE - 0.08, NORTH - 1.5 * SIDE + 0.06
    with rasterio.open(fine) as src:
        image, transform = src.read(1), src.transform
    v, u = np.mgrid[0:1000, 0:750].astype(np.float64) * gsd
    x = math.cos(angle) * u - math.sin(angle) * v
    y = math.sin(angle) * u + math.cos(angle) * v
    lon = lon0 + x / (M_LON * math.cos(math.radians(lat0)))
    lat = lat0 - y / M_LAT
    col = ((lon - transform.c) / transform.a).astype(np.float32)
    row = ((lat - transform.f) / transform.e).astype(np.float32)
    cut = cv2.remap(image, col, row, cv2.INTER_LINEAR)
    folder.mkdir()
    with rasterio.open(folder / "mosaico.tif", "w", driver="GTiff", width=750, height=1000,
                       count=3, dtype="uint8") as dst:  # fmt: skip
        dst.write(np.stack([cut, cut, cut]))
    document = {"mosaics": [{"id": "componente-1", "state": "built", "raster": "mosaico.tif"}]}
    (folder / "mosaico-relativo.json").write_text(json.dumps(document), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("triage")
    base = _texture(2400, 7)
    _national(root / "mss.tif", 0.0011, base)
    _national(root / "tm.tif", 0.00054, base)
    _sheets(root / "mi.gpkg")
    profile = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    profile.update(coarse_m=120.0, fine_m=60.0, keep_fraction=0.3, keep_min=3, report_top=5)
    (root / "perfil.json").write_text(json.dumps(profile), encoding="utf-8")
    mosaic = _relative_mosaic(root / "lote", root / "tm.tif")
    return {"root": root, "mosaic": mosaic}


def _options(world: dict[str, Path], out: str, **extra: Any) -> dict[str, Any]:
    root = world["root"]
    return {"gsd_m": 20.0, "coarse": root / "mss.tif", "fine": root / "tm.tif",
            "profile": root / "perfil.json", "out": root / out, "sheets": root / "mi.gpkg",
            "component": None, "cache": None, "truth": ["T5"], **extra}  # fmt: skip


def test_national_triage_ranks_the_true_sheet_writes_candidates_and_reuses_the_cache(
    world: dict[str, Path],
) -> None:
    report, code = triage_file(world["mosaic"], _options(world, "saida"))
    assert code == 0 and report["candidates"][0]["mi"] == "T5"
    assert report["truth"]["coarse"]["T5"] == 1 and report["truth"]["fine"]["T5"] == 1
    out = world["root"] / "saida"
    document = json.loads((out / "triagem.json").read_text(encoding="utf-8"))
    best = document["candidates"][0]
    assert document["schema_version"] == "1.0.0" and document["sheets"] == 9
    assert document["kept_after_coarse"] == 1  # the neighbours hold no centre: never kept
    assert abs(best["scale"] - 1) < 0.1 and abs(abs(best["rotation_deg"]) - 30) < 3
    # the footprint's first corner is where the cut started
    lon, lat = best["footprint"][0]
    assert (
        abs(lon - (WEST + 1.5 * SIDE - 0.08)) < 0.01
        and abs(lat - (NORTH - 1.5 * SIDE + 0.06)) < 0.01
    )
    with sqlite3.connect(out / "triagem.gpkg") as db:
        tables = {r[0] for r in db.execute("SELECT table_name FROM gpkg_contents")}
        first = db.execute("SELECT mi FROM candidatas WHERE position = 1").fetchone()
        sheets = db.execute(
            "SELECT mi, busca_mss, posicao_mss, busca_tm, posicao_tm FROM folhas"
        ).fetchall()
    assert tables == {"candidatas", "pegadas", "folhas"} and first == ("T5",)
    # every sheet seen, with what each search made of it
    assert len(sheets) == 9
    assert ("T5", "selecionada", 1, "selecionada", 1) in sheets
    others = [s for s in sheets if s[0] != "T5"]
    assert all(s[1] == "descartada" and s[3] == "nao_avaliada" and s[4] == 0 for s in others)
    cached = sorted((out / "cache" / "coarse").glob("*.npz"))
    assert len(cached) == 9
    # a second run reads every sheet from the cache and gives the same ranking
    again, _ = triage_file(world["mosaic"], _options(world, "saida"))
    assert [c["mi"] for c in again["candidates"]] == [c["mi"] for c in report["candidates"]]


def test_the_triage_refuses_what_breaks_its_contract(
    world: dict[str, Path], tmp_path: Path
) -> None:
    assert triage_file(world["mosaic"], _options(world, "a", gsd_m=0.0))[1] == 1
    assert triage_file(tmp_path / "nada", _options(world, "b"))[1] == 1
    document = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    assert parse_profile(document).coarse_m == 60.0
    for change in ({"fine_m": 90.0}, {"keep_min": 1.5}, {"ratio": 2}, {"extra": 1}):
        with pytest.raises(TriageError):
            parse_profile({**document, **change})


def test_ranking_keep_and_truth() -> None:
    rows = [{"mi": f"M{k}", "inliers": n} for k, n in enumerate((5, 40, 0, 40, 12))]
    order = ranked(rows)
    assert [r["mi"] for r in order] == ["M1", "M3", "M4", "M0", "M2"]
    profile = parse_profile(json.loads(OFFICIAL.read_text(encoding="utf-8")))
    assert [r["mi"] for r in kept(rows, profile)] == ["M1", "M3", "M4", "M0"]  # never inliers 0
    assert truth_positions(order, ["M4", "X"]) == {"M4": 3, "X": None}


def test_the_packaged_mi_grid_of_brazil() -> None:
    sheets = read_sheets(SHEETS)
    assert len(sheets) == 3055 and len({s["mi"] for s in sheets}) == 3055
    west = min(s["bounds"][0] for s in sheets)
    north = max(s["bounds"][3] for s in sheets)
    assert (west, north) == (-74.0, 5.5)
    sizes = {round(s["bounds"][2] - s["bounds"][0], 6) for s in sheets}
    assert sizes == {0.5}
