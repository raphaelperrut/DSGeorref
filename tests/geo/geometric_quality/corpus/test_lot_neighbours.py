"""The photos already delivered as the reference of the others (EPIC-101, ADR-075 D17)."""

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_neighbours import (
    SOURCE,
    neighbours_file,
)
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[4]
PROFILE = next((ROOT / "contracts").rglob("matching-profile-vizinhas-0.1.0.example.json"))
CRS, WEST, NORTH = "EPSG:32721", 740_000.0, 7_750_000.0
GSD, SIDE, STEP = 5.0, 1200, 700  # a photo of 6 km, 2.5 km of overlap


def _rights() -> dict[str, str]:
    return {"license": "NOASSERTION", "owner": "UNDECLARED", "access_basis": "Acervo",
            "known_restrictions": "NONE_KNOWN", "attribution": "Fotografias do lote"}  # fmt: skip


def _write(path: Path, image: Any, west: float, crs: str | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    profile: dict[str, Any] = {"driver": "GTiff", "width": SIDE, "height": SIDE, "count": 1}
    profile |= {"dtype": "uint8"}
    if crs:
        profile |= {"crs": crs, "transform": from_origin(west, NORTH, GSD, GSD)}
    with rasterio.open(path, "w", **profile) as out:
        out.write(image, 1)


@pytest.fixture
def lot(tmp_path: Path) -> Path:
    """Four photos in a strip: `a` and `b` delivered, `c` beside `b`, `d` far from every one."""
    rng = np.random.default_rng(11)
    ground = np.zeros((SIDE, 2 * STEP + SIDE))
    for sigma in (2.0, 5.0, 14.0):
        ground += cv2.GaussianBlur(rng.normal(0, 1, ground.shape), (0, 0), sigma) * sigma
    ground = (ground - ground.min()) / np.ptp(ground) * 220 + 20
    assets, pairs = [], []
    for k, name in enumerate(("foto-a", "foto-b", "foto-c", "foto-d")):
        shift = k * STEP if k < 3 else 20_000
        west = WEST + shift * GSD
        image = np.asarray(ground[:, (k % 3) * STEP :][:, :SIDE], np.uint8)
        _write(tmp_path / "fotos" / f"{name}.tif", image, west, None)
        if k < 2:
            _write(tmp_path / "final" / f"{name}_georref_epsg_32721.tif", image, west, CRS)
        raw = (tmp_path / "fotos" / f"{name}.tif").read_bytes()
        assets.append({"asset_id": name, "role": "target", "source_id": "fotos",
                       "path": f"fotos/{name}.tif", "sha256": hashlib.sha256(raw).hexdigest(),
                       "bytes": len(raw), "decade": 1960, "gsd_m": GSD, "leakage_group": "lote",
                       })  # fmt: skip
        reach, middle = 5_000, west + SIDE * GSD / 2
        bounds = [middle - reach, NORTH - SIDE * GSD - 1000, middle + reach, NORTH + 1000]
        pairs.append({"pair_id": f"{name}-operacional", "kind": "positive",
                      "target_asset_id": name, "reference_asset_id": "cena",
                      "reference_window": {"crs": CRS, "bounds": bounds},
                      "strata": {"decade": 1960}})  # fmt: skip
    assets.append({"asset_id": "cena", "role": "reference", "source_id": "satelite",
                   "path": "cena.tif", "sha256": "0" * 64, "bytes": 1, "decade": 2020,
                   "acquired": "2020-05-04", "gsd_m": 2.0, "crs": CRS})  # fmt: skip
    sources = [{"source_id": s, "kind": k, "provider": s, "custodian": s, "rights": _rights()}
               for s, k in (("fotos", "historical_aerial"), ("satelite", "reference_satellite"))
               ]  # fmt: skip
    manifest = {
        "schema_version": "1.3.0", "purpose": "operational", "corpus_id": "lote-teste",
        "corpus_version": "1.0.0", "description": "Lote de teste.",
        "storage": {"root_env": "DSGEOREF_CORPUS_ROOT", "in_repository": False},
        "strata": {"decade": [1960, 2020]}, "sources": sources, "assets": assets,
        "gcp_sets": [], "pairs": pairs,
        "splits": {"leakage_key": "leakage_group", "development": {"leakage_groups": ["lote"]},
                   "validation_protected": {"leakage_groups": []},
                   "holdout_blind": {"leakage_groups": []}},
    }  # fmt: skip
    (tmp_path / "manifesto.json").write_text(json.dumps(manifest), encoding="utf-8")
    check = {"photos": [{"photo_id": "foto-a"}, {"photo_id": "foto-b"}]}
    (tmp_path / "vizinhas-1.json").write_text(json.dumps(check), encoding="utf-8")
    return tmp_path


def test_a_photo_is_placed_by_the_ones_beside_it(lot: Path) -> None:
    out = lot / "alternativas" / "lote-vizinhas-1"
    told = io.StringIO()
    args = ["ops", "lot-neighbours", str(lot / "manifesto.json"), "--root", str(lot)]
    args += ["--check", str(lot / "vizinhas-1.json"), "--final", str(lot / "final")]
    assert cli.main([*args, "--out", str(out)], env={}, out=told) == 0
    report = json.loads(told.getvalue())
    rows = {r["photo_id"]: r for r in report["photos"]}
    assert set(rows) == {"foto-c", "foto-d"} and "reason" in rows["foto-d"]
    document = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    ref = next(a for a in document["assets"] if a["source_id"] == SOURCE)
    assert ref["decade"] == 1960 and "acquired" not in ref
    with rasterio.open(lot / ref["path"]) as made:
        assert made.crs.to_epsg() == 32721 and made.res == (5.0, 5.0)
        image, west = made.read(1), made.bounds.left
    # nothing from the printed frame of `b`: 4% of its side
    edge = WEST + (STEP + SIDE) * GSD - 0.04 * SIDE * GSD
    assert not image[:, int((edge - west) / 5.0) + 2 :].any() and image.any()
    told = io.StringIO()
    run = ["ops", "georef-run", str(out / "manifest.json"), "--profile", str(PROFILE)]
    run += ["--out", str(lot / "ia"), "--root", str(lot), "--pair", report["pairs"][0]]
    assert cli.main(run, env={}, out=told) == 0
    found = json.loads((lot / "ia" / f"{report['pairs'][0]}.json").read_text(encoding="utf-8"))
    matrix = np.asarray(found["homography"])
    corner = matrix @ [0, 0, 1]
    assert corner[:2] / corner[2] == pytest.approx([WEST + 2 * STEP * GSD, NORTH], abs=15)


def test_nothing_is_written_without_a_neighbour_or_with_a_bad_input(lot: Path) -> None:
    options: dict[str, Any] = {"check": lot / "vizinhas-1.json", "final": lot / "final"}
    options |= {"root": lot, "env": {}, "out": lot / "fora"}
    document = json.loads((lot / "manifesto.json").read_text(encoding="utf-8"))
    keep = [p for p in document["pairs"] if p["target_asset_id"] != "foto-c"]
    alone = lot / "so-d.json"
    alone.write_text(json.dumps(document | {"pairs": keep}), encoding="utf-8")
    assert neighbours_file(alone, options)[1] == 3 and not (lot / "fora").exists()
    whole = lot / "manifesto.json"
    assert neighbours_file(whole, options | {"final": lot / "fotos"})[1] == 1
    assert not (lot / "fora").exists()
    assert neighbours_file(whole, options | {"out": lot.parent / "outro"})[1] == 1
    (lot / "fora").mkdir()
    assert neighbours_file(whole, options)[1] == 1 and (lot / "fora").is_dir()
