"""EPIC-099 Lote 4 (ADR-076 D5): the reader of what is written on a photo, and the command that
chooses which photos to read. The models are small stand-ins; the real ones run only where they
are (DSGEOREF_TEXT_READER_DIR)."""

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import jsonschema
import numpy as np
import pytest
import rasterio
from dsgeorref_ai.contexts.ai_recovery.adapters.modelpacks.loading import PackRefused, load_reader
from dsgeorref_ai.contexts.ai_recovery.adapters.onnx import text
from dsgeorref_ai.contexts.ai_recovery.adapters.reading import command
from dsgeorref_ai.contexts.ai_recovery.domain import parse_manifest, parse_registry

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
REGISTRY = ROOT / "infra/ai/text-reader-registry.json"
PACK = ROOT / "infra/ai/model-packs/pp-ocrv3-onnx-1.0.0.json"
SCHEMA = ROOT / "contracts/contexts/ai_recovery/ai/leitura-de-texto/photo-notes.schema.json"
WEIGHTS = os.environ.get("DSGEOREF_TEXT_READER_DIR")
TOLD = {
    "pack_id": "p",
    "pack_version": "1",
    "pack_sha256": "a" * 64,
    "runtime": "onnxruntime",
    "runtime_version": "1.32.0",
}


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class Detector:
    """Text wherever the image is white."""

    def get_inputs(self) -> Any:
        return [SimpleNamespace(name="x")]

    def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
        assert feeds["x"].shape[2] % 32 == feeds["x"].shape[3] % 32 == 0
        return [(feeds["x"][:, :1] > 1.5).astype(np.float32)]


class Recogniser:
    """Reads "7" when the left end of the line is the brighter, and "L" when it is the right."""

    def get_inputs(self) -> Any:
        return [SimpleNamespace(name="x")]

    def get_modelmeta(self) -> Any:
        return SimpleNamespace(custom_metadata_map={"character": "7\nL"})

    def run(self, _: Any, feeds: dict[str, Any]) -> list[Any]:
        out = np.zeros((len(feeds["x"]), 3, 4), np.float32)
        for row, strip in enumerate(feeds["x"]):
            wide = int(np.flatnonzero(np.abs(strip[0]).sum(axis=0))[-1]) + 1
            left, right = strip[0, :, : wide // 2].mean(), strip[0, :, wide // 2 : wide].mean()
            out[row, 0, 1 if left > right else 2] = 0.95 if left > right else 0.6
            out[row, 1:, 0] = 1
        return [out]


def _reader(monkeypatch: pytest.MonkeyPatch) -> text.TextReader:
    monkeypatch.setattr(text, "sessions", lambda *_: ("1.32.0", [Detector(), Recogniser()]))
    return text.TextReader({}, 1, "1.16.0")


def test_the_pack_is_pinned_with_the_files_the_reader_needs() -> None:
    pack, registry = parse_manifest(_json(PACK)), parse_registry(_json(REGISTRY))
    entry = registry.matcher("leitor-de-texto")
    assert entry is not None and entry.opt_in
    pin = entry.pin(pack.pack_id, pack.version)
    assert pin is not None and pin.sha256 == pack.sha256 and pin.status == "provisional"
    assert {f.name for f in pack.files} == {text.DETECT, text.RECOGNISE}
    assert pack.license_spdx == "Apache-2.0"


def test_a_pack_without_its_files_or_that_does_not_read_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PackRefused):
        load_reader(PACK, tmp_path, REGISTRY, 1)
    other = ROOT / "infra/ai/model-packs/disk-lightglue-onnx-1.0.0.json"
    with pytest.raises(PackRefused):
        load_reader(other, tmp_path, ROOT / "infra/ai/matcher-registry.json", 1)


def test_what_a_line_says_is_the_likeliest_once_each_without_the_blanks() -> None:
    table = ["", "a", "b", " "]
    steps = np.eye(4)[[1, 1, 0, 1, 2, 2, 0]] * 0.8
    assert text.decoded(steps, table) == ("aab", pytest.approx(0.8))
    assert text.decoded(np.eye(4)[[0, 0]], table) == ("", 0.0)


def test_a_line_is_found_grown_and_read_both_ways_up(monkeypatch: pytest.MonkeyPatch) -> None:
    image = np.zeros((736, 736), np.uint8)
    image[100:140, 200:300], image[100:140, 300:400] = 255, 250  # level, brighter on the left
    image[400:500, 600:640], image[500:600, 600:640] = 250, 255  # standing on its side
    level, side = sorted(_reader(monkeypatch).read(image), key=lambda one: one.y)
    assert (level.text, level.turned, level.side) == ("7", "L", False)
    assert level.score > level.turned_score
    assert level.x == pytest.approx(300, abs=3) and level.y == pytest.approx(120, abs=3)
    assert side.side and side.x == pytest.approx(620, abs=3) and side.y == pytest.approx(500, abs=3)
    corners = np.array([[10, 10], [110, 10], [110, 30], [10, 30]], np.float32)
    grown = text._grown(corners)
    assert grown[0][0] < 10 and grown[0][1] < 10 and grown[2][0] > 110 and grown[2][1] > 30


def _lot(folder: Path, greys: dict[str, int], missing: list[str]) -> tuple[Path, Path]:
    photos = []
    for name, grey in greys.items():
        path = folder / f"{name}.tif"
        size = {"width": 400, "height": 400, "count": 1, "dtype": "uint8", "driver": "GTiff"}
        with rasterio.open(path, "w", **size) as made:
            made.write(np.full((1, 400, 400), grey, np.uint8))
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        photos.append({"name": name, "path": str(path), "sha256": sha, "width": 400, "height": 400})
    mosaic, adjusted = folder / "mosaico-relativo.json", folder / "ajuste.json"
    mosaic.write_text(json.dumps({"photos": photos}), encoding="utf-8")
    left = [{"name": n, "reason": "no_anchor"} for n in missing]
    adjusted.write_text(json.dumps({"without_suggestion": left}), encoding="utf-8")
    return mosaic, adjusted


def _reading(number: str, at: tuple[int, int]) -> dict[str, Any]:
    return {"text": number, "score": 0.9, "at": list(at)}


def test_only_the_photos_that_matter_are_read_whole_and_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mosaic, adjusted = _lot(tmp_path, {"falta": 10, "citada": 20, "outra": 30}, ["falta"])
    own = {10: "61001", 20: "61002", 30: "61003"}
    asked: list[tuple[int, bool]] = []

    def read_photo(gray: Any, reader: Any, corners: bool) -> list[dict[str, Any]]:
        grey = int(gray[0, 0])
        asked.append((grey, not corners))
        around = [_reading("61 002", (390, 200))] if grey == 10 else []
        return [_reading(own[grey], (20, 20)), *around]

    monkeypatch.setattr(command, "read_photo", read_photo)
    monkeypatch.setattr(command, "load_reader", lambda *_: (None, TOLD))
    out = tmp_path / "anotacoes"
    options = dict.fromkeys(("modelpack", "pack_dir", "registry"), "x")
    options |= {"adjusted": str(adjusted), "out": str(out)}
    report, code = command.read_file(mosaic, options)
    assert code == 0 and report["read"] == 4
    assert asked == [(10, True), (20, False), (20, True), (30, False)]
    for name, whole in (("falta", True), ("citada", True), ("outra", False)):
        document = _json(out / f"{name}.json")
        jsonschema.validate(document, _json(SCHEMA))
        assert document["whole"] is whole
    # what is there, read by the same pack, is not read again
    report, code = command.read_file(tmp_path, options)
    assert code == 0 and report["read"] == 0 and len(asked) == 4
    # a photo that changed is told, and the others go on
    (out / "outra.json").unlink()
    (tmp_path / "outra.tif").write_bytes(b"x")
    report, code = command.read_file(mosaic, options)
    assert code == 3 and list(report["problems"]) == ["outra"]
    # with every photo placed, the reader is not even loaded
    monkeypatch.setattr(command, "load_reader", lambda *_: pytest.fail("não devia carregar"))
    adjusted.write_text('{"without_suggestion": []}', encoding="utf-8")
    assert command.read_file(mosaic, options) == ({"ok": True, "read": 0, "missing": []}, 0)
    options["adjusted"] = str(tmp_path / "nenhum.json")
    assert command.read_file(mosaic, options)[1] == 1


def test_a_place_read_on_the_turned_image_comes_back_to_the_photo() -> None:
    class Marks:
        """Finds the one bright spot of the image; it stands on its side on the turned one."""

        def read(self, tile: Any) -> list[text.Line]:
            y, x = np.unravel_index(int(tile.argmax()), tile.shape)
            if tile[y, x] < 200:
                return []
            return [text.Line("61959", 0.6, "69619", 0.9, False, float(x), float(y))]

    gray = np.full((1000, 1400), 90, np.uint8)
    cv2.circle(gray, (1200, 150), 12, 255, -1)
    readings = command.read_photo(gray, Marks(), corners=False)  # type: ignore[arg-type]
    assert readings
    # on the ground of the photo the spot is one, and most lines say it is upside down
    near = [r for r in readings if abs(r["at"][0] - 1200) < 25 and abs(r["at"][1] - 150) < 25]
    assert len(near) >= 2 and {r["text"] for r in near} == {"69619"}


@pytest.mark.skipif(not WEIGHTS, reason="DSGEOREF_TEXT_READER_DIR aponta os arquivos do pack")
def test_the_real_models_read_a_number() -> None:
    reader, told = load_reader(PACK, Path(str(WEIGHTS)), REGISTRY, 2)
    assert told["pack_id"] == "pp-ocrv3-onnx"
    image = np.full((400, 700), 170, np.uint8)
    cv2.putText(image, "61959", (150, 220), cv2.FONT_HERSHEY_SIMPLEX, 3, 0, 6)
    assert "61959" in {one.text for one in reader.read(image)}
