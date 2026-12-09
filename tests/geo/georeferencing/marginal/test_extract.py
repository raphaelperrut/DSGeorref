"""EPIC-048 Lote 2: the first version of the marginal metadata, read from the regions of
the margins by an optional OCR engine (REQ-MTD-001). Every field is proposed with its
raw text, confidence, engine and region; a crop the engine cannot read is set aside and
the others go on; without an engine the fields come from a person."""

import hashlib
import io
import json
import shutil
from pathlib import Path

import cv2
import jsonschema
import numpy as np
import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main
from dsgeorref_geo.contexts.georeferencing.adapters.marginal import ocr
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.commands import (
    metadata_extract_file,
)
from dsgeorref_geo.contexts.georeferencing.adapters.marginal.extracting import extract
from dsgeorref_geo.contexts.georeferencing.domain import marginal as mg
from numpy.typing import NDArray

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/georeferencing/geo/metadados-marginais"
SCHEMA = json.loads((CONTRACT / "marginal-metadata.schema.json").read_text(encoding="utf-8"))
STAMPS = {
    "r001": (["ESC 1:60.000  FOTO 0123  FX 07", "12 MAI 1965  10h35"], "horizontal"),
    "r002": (["ROLO R-12  PROJETO AST-10", "f = 152,40 mm  H 9.100 m"], "vertical"),
}


def _regions(folder: Path) -> Path:
    """A regions folder like ops metadata-regions writes, with printed stamps (the
    vertical one runs upwards, as text along a left margin does)."""
    folder.mkdir()
    regions = []
    for rid, (lines, orientation) in STAMPS.items():
        image = np.full((40 + 45 * len(lines), 900), 235, np.uint8)
        for i, text in enumerate(lines):
            cv2.putText(
                image, text, (15, 45 + 45 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.1, 20, 2, cv2.LINE_AA
            )
        if orientation == "vertical":
            image = cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
        crop = folder / f"{rid}.png"
        cv2.imwrite(str(crop), image)
        height, width = image.shape
        sha = hashlib.sha256(crop.read_bytes()).hexdigest()
        regions.append(
            {
                "id": rid,
                "box": [0, 0, width, height],
                "side": "top" if orientation == "horizontal" else "left",
                "orientation": orientation,
                "crop": {"name": crop.name, "sha256": sha, "width": width, "height": height},
            }
        )
    photo = {"sha256": "a" * 64, "width": 3000, "height": 3000}
    document = mg.regions_document(photo, "b" * 64, mg.RegionSettings(), 1.0, regions)
    (folder / "regions.json").write_text(json.dumps(document), encoding="utf-8")
    return folder


class Fake:
    """An engine that reads every image as the same lines, but fails on its first
    `failures` reads (both turns of the first region), and keeps the shapes it saw."""

    name, version = "falso", "1.0"

    def __init__(self, lines: list[mg.Line], failures: int = 0) -> None:
        self.lines, self.failures = lines, failures
        self.shapes: list[tuple[int, ...]] = []

    def read(self, image: NDArray[np.uint8]) -> list[mg.Line]:
        self.shapes.append(image.shape)
        if len(self.shapes) <= self.failures:
            raise ocr.OcrFailed("motor caiu")
        return self.lines


def test_every_field_is_proposed_with_its_provenance(tmp_path: Path) -> None:
    folder = _regions(tmp_path / "regioes")
    engine = Fake([mg.Line("ESC 1:60.000  FOTO 0123", 0.9), mg.Line("DATA 12.5.65", 0.6)])
    report = extract(folder, tmp_path / "m.json", engine)
    document = report["document"]
    jsonschema.validate(document, SCHEMA)
    found = mg.parse_metadata(document)
    assert (
        found.regions_sha256 == hashlib.sha256((folder / "regions.json").read_bytes()).hexdigest()
    )
    assert {e.status for e in found.entries} == {"proposed"} and found.parent_sha256 is None
    fields = {f["name"]: f for f in document["fields"] if f["name"] != "free_text"}
    assert fields["scale"]["value"] == 60000 and fields["scale"]["method"] == {
        "kind": "ocr",
        "engine": "falso",
        "version": "1.0",
    }
    assert fields["date"]["value"] is None and fields["date"]["raw"] == "12.5.65"  # never guessed
    assert report["sha256"] == hashlib.sha256((tmp_path / "m.json").read_bytes()).hexdigest()
    assert len(engine.shapes) == 4  # each region read both ways


def test_a_crop_the_engine_cannot_read_is_set_aside(tmp_path: Path) -> None:
    folder = _regions(tmp_path / "regioes")
    report = extract(folder, tmp_path / "m.json", Fake([mg.Line("FOTO 7", 0.9)], failures=1))
    assert report["set_aside"] == [{"region": "r001", "problem": "motor caiu"}]
    assert [(f["name"], f["region"]) for f in report["document"]["fields"]] == [
        ("photo_number", "r002")
    ]


def test_without_an_engine_the_fields_come_from_a_person(tmp_path: Path) -> None:
    folder = _regions(tmp_path / "regioes")
    report, code = metadata_extract_file(folder, tmp_path / "m.json", engine="none")
    assert code == 0 and report["document"]["fields"] == [] and report["engine"] is None
    assert "transcreva à mão" in report["warnings"][0]
    review = {
        "schema_version": "1.0.0",
        "parent_sha256": report["sha256"],
        "author": "Owner",
        "reason": "transcrição manual",
        "created": "2026-12-09",
        "changes": [{"action": "add", "name": "scale", "raw": "1:60.000", "region": "r001"}],
    }
    path = tmp_path / "revisao.json"
    path.write_text(json.dumps(review), encoding="utf-8")
    env, out = {"DSGEOREF_LANGUAGE": "pt-BR"}, io.StringIO()
    argv = ["ops", "metadata-review", str(tmp_path / "m.json"), "--review", str(path)]
    assert main.main([*argv, "--out", str(tmp_path / "v2.json")], env, out, io.StringIO()) == 0
    added = json.loads(out.getvalue())["document"]["fields"]
    assert [(f["name"], f["value"], f["status"]) for f in added] == [("scale", 60000, "reviewed")]


def test_missing_engine_or_language_is_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _regions(tmp_path / "regioes")
    monkeypatch.setattr(ocr.shutil, "which", lambda _: None)
    report, code = metadata_extract_file(folder, tmp_path / "m.json")
    assert code == 0 and "tesseract ausente" in report["warnings"][0]


def test_refusals(tmp_path: Path) -> None:
    folder = _regions(tmp_path / "regioes")
    assert metadata_extract_file(folder, tmp_path / "m.json", engine="none")[1] == 0
    again, code = metadata_extract_file(folder, tmp_path / "m.json", engine="none")
    assert code == 3 and "nunca é sobrescrita" in again["problems"][0]
    (folder / "r002.png").write_bytes(b"x")
    found, code = metadata_extract_file(folder, tmp_path / "n.json", engine="none")
    assert code == 3 and "r002" in found["problems"][0] and not (tmp_path / "n.json").exists()
    assert metadata_extract_file(tmp_path / "nada", tmp_path / "o.json")[1] == 1
    assert metadata_extract_file(folder, tmp_path / "p.json", engine="gpt")[1] == 1


def test_tesseract_lines_from_tsv() -> None:
    tsv = "\n".join(
        [
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
            "4\t1\t1\t1\t1\t0\t0\t0\t9\t9\t-1\t",
            "5\t1\t1\t1\t1\t1\t0\t0\t9\t9\t90\tESC",
            "5\t1\t1\t1\t1\t2\t0\t0\t9\t9\t70\t1:60.000",
            "5\t1\t1\t1\t2\t1\t0\t0\t9\t9\t50\tFOTO",
            "5\t1\t1\t1\t2\t2\t0\t0\t9\t9\tx\tbad",
        ]
    )
    assert ocr.parse_tsv(tsv) == [mg.Line("ESC 1:60.000", 0.8), mg.Line("FOTO", 0.5)]


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract indisponível")
def test_tesseract_reads_printed_stamps(tmp_path: Path) -> None:
    folder = _regions(tmp_path / "regioes")
    try:
        engine = ocr.tesseract("eng")
    except ocr.OcrUnavailable as error:
        pytest.skip(str(error))
    report = extract(folder, tmp_path / "m.json", engine)
    values = {f["name"]: f["value"] for f in report["document"]["fields"]}
    assert report["engine"]["version"].endswith("(eng, psm 6)")
    assert values["scale"] == 60000 and values["photo_number"] == "0123"
    assert values["roll"] == "R-12" and values["focal_length_mm"] == 152.4  # read upwards
