"""One more look for the photos without a file, where the adjusted mosaic says they fall
(EPIC-099, ADR-076 D3, REQ-ANC-003)."""

import hashlib
import io
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import rasterio
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_again import again_file
from pyproj import CRS, Transformer
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[4]
MATCHING = next((ROOT / "contracts").rglob("matching-profile-vizinhas-0.1.0.example.json"))
SGV = next((ROOT / "contracts").rglob("sgv-profile.example.json"))
ANCHORING = ROOT / "infra/mosaic-profiles/ancoragem-0.1.0.json"
EPSG, WEST, NORTH = "EPSG:31981", 740_000.0, 7_750_000.0
GSD, SIDE, STEP = 5.0, 1200, 600  # photos of 6 km, half of it shared with the next
NAMES = ("foto_a", "foto_b", "foto_c", "foto_d")


def _slug(name: str) -> str:
    return name.replace("_", "-")


def _tif(path: Path, image: Any, corner: tuple[float, float] | None) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    height, width = image.shape
    profile: dict[str, Any] = {"driver": "GTiff", "width": width, "height": height, "count": 1}
    profile |= {"dtype": "uint8"}
    if corner:
        profile |= {"crs": EPSG, "transform": from_origin(*corner, GSD, GSD)}
    with rasterio.open(path, "w", **profile) as out:
        out.write(image, 1)
    raw = path.read_bytes()
    return {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def _source(name: str, kind: str) -> dict[str, Any]:
    rights = {"license": "NOASSERTION", "owner": "UNDECLARED", "access_basis": "Acervo",
              "known_restrictions": "NONE_KNOWN", "attribution": name}  # fmt: skip
    return {"source_id": name, "kind": kind, "provider": name, "custodian": name, "rights": rights}


def _manifest(sources: list[Any], assets: list[Any], pairs: list[Any]) -> dict[str, Any]:
    empty: dict[str, Any] = {"leakage_groups": []}
    return {
        "schema_version": "1.3.0", "purpose": "operational", "corpus_id": "lote-teste",
        "corpus_version": "1.0.0", "description": "Lote de teste.",
        "storage": {"root_env": "DSGEOREF_CORPUS_ROOT", "in_repository": False},
        "strata": {"decade": [1960, 2020]}, "sources": sources, "assets": assets,
        "gcp_sets": [], "pairs": pairs,
        "splits": {"leakage_key": "leakage_group", "development": {"leakage_groups": ["lote"]},
                   "validation_protected": empty, "holdout_blind": empty},
    }  # fmt: skip


def _pair(name: str, middle: float) -> dict[str, Any]:
    south = NORTH - SIDE * GSD
    bounds = [middle - 4000, south - 1000, middle + 4000, NORTH + 1000]
    return {"pair_id": f"{_slug(name)}-operacional", "kind": "positive",
            "target_asset_id": _slug(name), "reference_asset_id": "cena",
            "reference_window": {"crs": EPSG, "bounds": bounds},
            "strata": {"decade": 1960}}  # fmt: skip


def _delivery(folder: Path, name: str, k: int) -> None:
    """A delivered photo as the anchors read it: its verdict and its points."""
    lines = [f"#CRS: {CRS.from_user_input(EPSG).to_wkt()}", "mapX,mapY,sourceX,sourceY,enable"]
    for x in (150, 450, 750, 1050):
        for y in (150, 450, 750, 1050):
            east, north = WEST + (k * STEP + x) * GSD, NORTH - y * GSD
            lines.append(f"{east},{north},{x},{-y},1")
    (folder / "pontos").mkdir(parents=True, exist_ok=True)
    points = folder / "pontos" / f"{_slug(name)}-operacional-v1.points"
    points.write_text("\n".join(lines) + "\n", encoding="utf-8")
    text = json.dumps({"verdict": "accepted"})
    (folder / f"{name}_georref.sgv-verdict.json").write_text(text, encoding="utf-8")


@pytest.fixture
def lot(tmp_path: Path) -> Path:
    """A strip of four: `a` and `b` delivered; `c` looked for 20 km away and not found; `d`
    never placed, so out of the manifest, and its picture is of somewhere else."""
    rng = np.random.default_rng(5)
    ground = np.zeros((SIDE + 800, 3 * STEP + SIDE + 800))
    for sigma in (2.0, 5.0, 14.0):
        ground += cv2.GaussianBlur(rng.normal(0, 1, ground.shape), (0, 0), sigma) * sigma
    grey = np.asarray((ground - ground.min()) / np.ptp(ground) * 220 + 20, np.uint8)
    corner = WEST - 400 * GSD, NORTH + 400 * GSD
    scene = _tif(tmp_path / "cena.tif", grey, corner)
    other = _tif(tmp_path / "outra.tif", grey[::-1].copy(), (WEST + 500_000, NORTH))
    assets, photos = [], []
    for k, name in enumerate(NAMES):
        image = grey[400 : 400 + SIDE, 400 + k * STEP :][:, :SIDE]
        image = np.ascontiguousarray(image[::-1] if name == "foto_d" else image)
        told = _tif(tmp_path / "fotos" / f"{name}.tif", image, None)
        photos.append({"name": name, "file": f"{name}.tif", "path": f"/x/{name}.tif",
                       "sha256": told["sha256"], "width": SIDE, "height": SIDE})  # fmt: skip
        asset = {"asset_id": _slug(name), "role": "target", "source_id": "lote-fotos-aereas",
                 "path": f"fotos/{name}.tif", "decade": 1960, "gsd_m": GSD,
                 "leakage_group": "lote"}  # fmt: skip
        assets.append(asset | told)
    reference = {"role": "reference", "decade": 2020, "acquired": "2020-05-04", "gsd_m": GSD,
                 "crs": EPSG}  # fmt: skip
    scenes = [
        {"asset_id": "cena", "source_id": "satelite", "path": "cena.tif"} | reference | scene,
        {"asset_id": "outra", "source_id": "satelite", "path": "outra.tif"} | reference | other,
    ]
    sources = [_source("lote-fotos-aereas", "historical_aerial"),
               _source("satelite", "reference_satellite")]  # fmt: skip
    middle = [WEST + (k * STEP + SIDE / 2) * GSD for k in range(4)]
    middle[2] += 20_000
    pairs = [_pair(name, at) for name, at in zip(NAMES[:3], middle, strict=False)]
    document = _manifest(sources, assets[:3] + scenes, pairs)
    (tmp_path / "manifesto.json").write_text(json.dumps(document), encoding="utf-8")
    # what a round of the cascade added: the same place from another source
    tm = scenes[0] | {"asset_id": "cena-tm", "source_id": "landsat-tm", "path": "cena-tm.tif",
                      "decade": 1980, "acquired": "1984-08-14", "gsd_m": 30.0}  # fmt: skip
    (tmp_path / "cena-tm.tif").write_bytes((tmp_path / "cena.tif").read_bytes())
    more = _manifest([*sources, _source("landsat-tm", "reference_satellite")],
                     [*document["assets"], tm], pairs)  # fmt: skip
    more["strata"] = {"decade": [1960, 1980, 2020]}
    (tmp_path / "rodada-1.json").write_text(json.dumps(more), encoding="utf-8")
    beside = [[1.0, 0.0, -float(STEP)], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    links = [{"a": a, "b": b, "inliers": 300, "homography": beside}
             for a, b in pairwise(NAMES)]  # fmt: skip
    whole = {"id": "componente-1", "photos": list(NAMES), "dropped_overlaps": []}
    mosaic = {"schema_version": "1.2.0", "work_scale": 1, "photos": photos, "pairs": links,
              "weak_bridges_dropped": [], "mosaics": [whole]}  # fmt: skip
    (tmp_path / "mosaico").mkdir()
    (tmp_path / "mosaico/mosaico-relativo.json").write_text(json.dumps(mosaic), encoding="utf-8")
    for k, name in enumerate(NAMES[:2]):
        _delivery(tmp_path / "final", name, k)
    check = {"photos": [{"photo_id": _slug(n), "status": "agrees"} for n in NAMES[:2]]}
    (tmp_path / "vizinhas-1.json").write_text(json.dumps(check), encoding="utf-8")
    return tmp_path


def _ops(*args: Any) -> tuple[dict[str, Any], int]:
    told = io.StringIO()
    code = cli.main(["ops", *(str(a) for a in args)], env={}, out=told)
    return json.loads(told.getvalue()), code


def _adjusted(lot: Path) -> Path:
    mosaic, anchors, out = lot / "mosaico", lot / "ancoras.json", lot / "ajuste.json"
    _ops("relative-mosaic-anchors", mosaic, "--delivery", lot / "final", "--check",
         lot / "vizinhas-1.json", "--profile", ANCHORING, "--out", anchors)  # fmt: skip
    assert _ops("relative-mosaic-adjust", mosaic, "--anchors", anchors, "--profile", ANCHORING,
                "--out", out)[1] == 0  # fmt: skip
    return out


def test_component_bootstrap_independent_gcps_homography_and_sgv(lot: Path) -> None:
    adjusted = _adjusted(lot)
    out = lot / "ajuste-1"
    report, code = _ops("lot-look-again", lot / "manifesto.json", lot / "rodada-1.json",
                        "--adjusted", adjusted, "--check", lot / "vizinhas-1.json",
                        "--out", out, "--root", lot)  # fmt: skip
    assert code == 0 and [r["name"] for r in report["photos"]] == ["foto_c", "foto_d"]
    manifest = out / "manifest.json"
    document = json.loads(manifest.read_text(encoding="utf-8"))
    # one pair per source, never with the scene of elsewhere, and none for a delivered photo
    again = [p for p in document["pairs"] if "-ajuste-" in p["pair_id"]]
    assert {(p["target_asset_id"], p["reference_asset_id"]) for p in again} == {
        (photo, ref) for photo in ("foto-c", "foto-d") for ref in ("cena", "cena-tm")
    }
    assert [p["pair_id"] for p in document["pairs"] if p not in again] == [
        "foto-a-operacional", "foto-b-operacional"]  # fmt: skip
    first = next(p for p in again if p["pair_id"] == "foto-c-ajuste-satelite")
    west, south, east, north = first["reference_window"]["bounds"]
    centre = WEST + (2 * STEP + SIDE / 2) * GSD, NORTH - SIDE / 2 * GSD
    assert west < centre[0] - 3000 and east > centre[0] + 3000 and east - west < 9000
    assert south < centre[1] - 3000 and north > centre[1] + 3000

    chosen = [a for name in ("foto-c", "foto-d") for a in ("--pair", f"{name}-ajuste-satelite")]
    run = lot / "ia"
    _ops("georef-run", manifest, "--profile", MATCHING, "--out", run, "--root", lot, *chosen)
    _ops("georef-verify", manifest, "--candidates", run, "--sgv-profile", SGV,
         "--out", lot / "vereditos", "--root", lot)  # fmt: skip
    found = json.loads((run / "foto-c-ajuste-satelite.json").read_text(encoding="utf-8"))
    # its own points and its own homography, found where the lot had not looked
    points = json.loads((run / "foto-c-ajuste-satelite.gcps.json").read_text(encoding="utf-8"))
    assert found["status"] == "estimated" and points["summary"]["used"] > 20
    corner = np.asarray(found["homography"]) @ [0, 0, 1]
    assert corner[:2] / corner[2] == pytest.approx([WEST + 2 * STEP * GSD, NORTH], abs=15)
    row = next(p for p in json.loads(adjusted.read_text(encoding="utf-8"))["photos"]
               if p["name"] == "foto_c")  # fmt: skip
    assert found["homography"] != row["to_ground"]
    verdict = lot / "vereditos" / "foto-c-ajuste-satelite.json"
    assert json.loads(verdict.read_text(encoding="utf-8"))["verdict"] in ("accepted", "reviewable")
    # `d` hangs from the mosaic as well as `c`, but its picture does not match the ground: a
    # good place from the component is worth nothing without evidence of its own
    apart = json.loads((run / "foto-d-ajuste-satelite.json").read_text(encoding="utf-8"))
    refused = lot / "vereditos" / "foto-d-ajuste-satelite.json"
    assert apart["status"] != "estimated" or (
        json.loads(refused.read_text(encoding="utf-8"))["verdict"] == "rejected"
    )


def test_a_delivered_photo_is_never_looked_for_again(lot: Path) -> None:
    adjusted = _adjusted(lot)
    document = json.loads(adjusted.read_text(encoding="utf-8"))
    row = next(p for p in document["photos"] if p["name"] == "foto_b")
    keys = ("name", "longitude", "latitude", "turn_deg", "uncertainty_m")
    document["suggestions"].append({k: row[k] for k in keys})  # it disagrees, but has a file
    adjusted.write_text(json.dumps(document), encoding="utf-8")
    options: dict[str, Any] = {"adjusted": adjusted, "check": lot / "vizinhas-1.json"}
    options |= {"root": lot, "env": {}, "out": lot / "de-novo"}
    report, code = again_file([lot / "manifesto.json"], options)
    assert code == 0 and report["kept"] == ["foto_b"]
    assert all(not p["pair_id"].startswith("foto-b") for p in report["pairs"])
    assert again_file([lot / "manifesto.json"], options)[1] == 1  # never overwritten


def test_without_an_image_there_or_with_a_bad_input_nothing_is_written(lot: Path) -> None:
    adjusted, manifest = _adjusted(lot), lot / "manifesto.json"
    options: dict[str, Any] = {"adjusted": adjusted, "check": lot / "vizinhas-1.json"}
    options |= {"root": lot, "env": {}, "out": lot / "de-novo"}
    document = json.loads(adjusted.read_text(encoding="utf-8"))
    to = Transformer.from_crs(EPSG, 4674, always_xy=True)
    for row in document["suggestions"]:
        row["longitude"], row["latitude"] = to.transform(WEST + 200_000, NORTH)
    far = lot / "longe.json"
    far.write_text(json.dumps(document), encoding="utf-8")
    report, code = again_file([manifest], options | {"adjusted": far})
    assert code == 3 and all("nenhuma imagem" in r["reason"] for r in report["photos"])
    document["suggestions"] = [document["suggestions"][0] | {"name": "sumida"}]
    far.write_text(json.dumps(document), encoding="utf-8")
    report, code = again_file([manifest], options | {"adjusted": far})
    assert code == 3 and "não encontrada" in report["photos"][0]["reason"]
    # a document that is not the adjustment's
    assert again_file([manifest], options | {"adjusted": lot / "vizinhas-1.json"})[1] == 1
    assert not (lot / "de-novo").exists()
