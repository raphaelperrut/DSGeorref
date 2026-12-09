"""EPIC-048 Lote 1: the regions of the margins of a photo, cut from its analysis mask
(REQ-MTD-001). Only the margins are read: no region touches the terrain; the photo is
only read; the mask must be the photo's; regions.json is never written twice."""

import hashlib
import io
import json
import shutil
import warnings
from pathlib import Path

import cv2
import jsonschema
import numpy as np
import rasterio
from conftest import METADATA, TERRAIN, Scan
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands import (
    metadata_regions_file,
)
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.regioning import group
from dsgeorref_geo.contexts.georeferencing.adapters.masking.commands import mask_build_file
from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg
from rasterio.errors import NotGeoreferencedWarning

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
MASKS = ROOT / "contracts/contexts/georeferencing/geo/mascara-analitica"
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/metadados-marginais"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _classes(folder: Path) -> np.ndarray:
    with (
        warnings.catch_warnings(category=NotGeoreferencedWarning, action="ignore"),
        rasterio.open(folder / "analysis-mask.tif") as src,
    ):
        return np.asarray(src.read(1))


def _mask(scanned: Scan, tmp: Path) -> Path:
    folder = tmp / "mascara"
    assert (
        mask_build_file(scanned.path, MASKS / "examples/mask-profile.example.json", folder)[1] == 0
    )
    return folder


def test_regions_are_the_marks_of_the_margins(scanned: Scan, tmp_path: Path) -> None:
    mask, before = _mask(scanned, tmp_path), _sha(scanned.path)
    document, code = metadata_regions_file(scanned.path, mask, tmp_path / "r")
    assert code == 0 and _sha(scanned.path) == before
    schema = json.loads((CONTRACT / "marginal-regions.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(document, schema)
    assert document["mask_sha256"] == _sha(mask / "analysis-mask.json")
    regions = document["regions"]
    # Four fiducial crosses and the legend, in reading order.
    assert [r["id"] for r in regions] == ["r001", "r002", "r003", "r004", "r005"]
    assert [r["side"] for r in regions] == ["top", "top", "bottom", "bottom", "bottom"]
    legend = next(r for r in regions if r["crop"]["width"] > 200)
    x0, y0, x1, y1 = legend["box"]
    lx0, ly0, lx1, ly1 = legend["box"]
    truth = scanned.truth
    rows, cols = np.nonzero(truth[1700:, 850:1250] == METADATA)
    assert x0 <= 850 + cols.min() and 850 + cols.max() < x1
    assert y0 <= 1700 + rows.min() and 1700 + rows.max() < y1
    assert legend["orientation"] == "horizontal"
    classes = _classes(mask)
    for region in regions:  # only the margins: the terrain in a box is never shown
        x0, y0, x1, y1 = region["box"]
        crop = tmp_path / "r" / region["crop"]["name"]
        image = cv2.imread(str(crop), cv2.IMREAD_UNCHANGED)
        assert _sha(crop) == region["crop"]["sha256"]
        assert image.shape == (y1 - y0, x1 - x0) and image.dtype == np.uint8
        terrain = classes[y0:y1, x0:x1] == TERRAIN
        assert len(np.unique(image[terrain])) <= 1  # one flat tone, whatever it hid
    legend_terrain = classes[ly0:ly1, lx0:lx1] == TERRAIN
    assert legend_terrain.any()  # the frame is turned: the legend's box crosses terrain


def test_the_example_is_what_the_command_writes(scanned: Scan, tmp_path: Path) -> None:
    document, _ = metadata_regions_file(scanned.path, _mask(scanned, tmp_path), tmp_path / "r")
    example = json.loads((CONTRACT / "examples/marginal-regions.example.json").read_text("utf-8"))
    assert example == document  # the synthetic scan of conftest.py rebuilds the example


def test_refusals(scanned: Scan, tmp_path: Path) -> None:
    mask = _mask(scanned, tmp_path)
    assert metadata_regions_file(scanned.path, mask, tmp_path / "r")[1] == 0
    again, code = metadata_regions_file(scanned.path, mask, tmp_path / "r")
    assert code == 3 and "nunca é sobrescrito" in again["problems"][0]
    other = tmp_path / "outra.tif"
    shutil.copy(scanned.path, other)
    with other.open("ab") as handle:
        handle.write(b"\0")
    found, code = metadata_regions_file(other, mask, tmp_path / "r2")
    assert code == 3 and "outra foto" in found["problems"][0]
    assert not (tmp_path / "r2").exists()
    (mask / "analysis-mask.tif").write_bytes(b"x")
    assert metadata_regions_file(scanned.path, mask, tmp_path / "r3")[1] == 3
    assert metadata_regions_file(tmp_path / "nada.tif", mask, tmp_path / "r4")[1] == 1


def test_margins_without_marks_have_no_regions() -> None:
    settings = mg.RegionSettings()
    assert group(np.zeros((100, 120), np.bool_), (1200, 1000), settings) == []
    dust = np.zeros((100, 120), np.bool_)
    dust[5:7, 5:7] = True  # 4 marked pixels: dust
    assert group(dust, (1200, 1000), settings) == []


def test_the_cli_cuts_the_regions(scanned: Scan, tmp_path: Path) -> None:
    mask = _mask(scanned, tmp_path)
    env, out = {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO()
    argv = ["ops", "metadata-regions", str(scanned.path), "--mask", str(mask)]
    assert main.main([*argv, "--out", str(tmp_path / "r")], env, out, io.StringIO()) == 0
    assert len(json.loads(out.getvalue())["regions"]) == 5
    assert (tmp_path / "r/regions.json").is_file()
