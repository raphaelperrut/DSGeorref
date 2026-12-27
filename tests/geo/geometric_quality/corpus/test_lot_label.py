"""The label of the box of photographs and the outline of the lot (EPIC-034, ADR-085)."""

import json
import re
import zlib
from pathlib import Path

import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import lot_label, lot_outline
from dsgeorref_geo.contexts.reference_discovery.adapters.told_places import named_grid
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[4]
CONTRACT = (
    ROOT / "contracts/contexts/result_reporting/geo/resultados-do-lote/lot-outline.schema.json"
)


def _photo(folder: Path, name: str, west: float, north: float, side: float = 0.2) -> None:
    folder.mkdir(exist_ok=True)
    mask = np.full((1, 400, 400), 255, np.uint8)
    path = folder / f"{name}_georref_epsg_4674.validity.tif"
    with rasterio.open(path, "w", driver="GTiff", width=400, height=400, count=1, dtype="uint8",
                       crs="EPSG:4674", transform=from_origin(west, north, side / 400, side / 400),
                       ) as out:  # fmt: skip
        out.write(mask)


def _said(pdf: Path) -> str:
    raw = pdf.read_bytes()
    streams = re.findall(rb"/FlateDecode >>\nstream\n(.*?)\nendstream", raw, re.S)
    assert raw.startswith(b"%PDF-") and streams
    drawn = b"\n".join(map(zlib.decompress, streams)).decode("ascii")
    said = re.findall(r"<([0-9a-f]+)> Tj", drawn)
    return "\n".join(bytes.fromhex(text).decode("cp1252") for text in said)


def test_the_label_is_named_by_the_sheet_that_has_most_of_the_photos(tmp_path: Path) -> None:
    # 2336 goes from 49 to 49.5 W and 17 to 17.5 S; the second photo crosses to 2337
    _photo(tmp_path / "final", "a", -49.25, -17.1)
    _photo(tmp_path / "final", "b", -49.12, -17.2)
    page, outline = lot_label.label(tmp_path / "final", tmp_path / "etiqueta", "Vale / Lote 1")
    assert page.name.startswith("MI_2336_") and page.suffix == ".pdf"
    assert not re.search(r"[^\w.-]", page.name)
    assert "MI 2336" in _said(page) and "SE-22-X-D-I" in _said(page)
    document = json.loads(outline.read_text(encoding="utf-8"))
    jsonschema.validate(document, json.loads(CONTRACT.read_text(encoding="utf-8")))
    told = document["features"][0]["properties"]
    assert [s["mi"] for s in told["sheets"]] == ["2336", "2337"]
    assert sum(s["part"] for s in told["sheets"]) == pytest.approx(1, abs=0.01)
    points = np.vstack(document["features"][0]["geometry"]["coordinates"])
    assert points.min(0) == pytest.approx([-49.25, -17.4], abs=0.01)
    assert points.max(0) == pytest.approx([-48.92, -17.1], abs=0.01)


def test_nothing_is_drawn_without_a_photo(tmp_path: Path) -> None:
    (tmp_path / "final").mkdir()
    with pytest.raises(ValueError):
        lot_label.label(tmp_path / "final", tmp_path / "etiqueta", "Lote 1")
    assert not list(tmp_path.rglob("*.pdf"))


def test_a_photo_refused_in_the_review_is_not_in_the_box_any_more(tmp_path: Path) -> None:
    final = tmp_path / "final"
    final.mkdir()
    _photo(final, "a", -49.3, -17.1)
    _photo(final, "b", -48.9, -17.1)
    decided = {"photos": {"b": {"decision": "refused"}, "a": {"decision": "approved"}}}
    (tmp_path / "revisao.json").write_text(json.dumps(decided), encoding="utf-8")
    both = lot_outline.outline(final)[0]
    _, drawn = lot_label.label(final, tmp_path / "x", "Lote 1", tmp_path / "revisao.json")
    left = json.loads(drawn.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"]
    assert (len(both), len(left)) == (2, 1)
    assert max(x for ring in left for x, _ in ring) < -49.0


def test_the_sheets_have_the_names_of_the_national_index() -> None:
    grid = named_grid()
    assert grid["2336"] == (-99, -35, "SE-22-X-D-I")
