"""`dsgeorref ops relative-mosaic-read MOSAIC --adjusted FILE --modelpack FILE --pack-dir DIR
--registry FILE --out DIR [--threads N]` (EPIC-099 Lote 4, ADR-076 D5): reads what is written on
the photos, only when the adjusted mosaic could not place some of them.

What the crews of the time wrote says where a photo belongs: its own number in a corner and, by
hand along the edges, the numbers of the photos around it. So, in this order:

1. the photos the adjustment left out (`without_suggestion`) are read whole;
2. of every other photo, the corners, for its own number;
3. of those, the ones whose number is written on a photo of step 1, whole: they were noted by
   the same hands, and carry the number of the missing one on the edge that faces it.

Each photo is read with its grey evened out and with only its dark strokes, straight and turned,
and every reading is kept with its place in pixels of the whole photo: one that comes up in
two passes counts, one alone may be a slip. A photo already in DIR, read as much and with the
same pack, is not read again. One that cannot be read is told and does not stop the others.
Exit 0 read, or nothing to read; 3 some photo could not be read; 1 unusable input.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.errors import RasterioError

from ...domain import RecoveryError
from ..modelpacks.loading import PackRefused, load_reader
from ..onnx.runtime import ModelUnreadable, RuntimeUnavailable
from ..onnx.text import Line, TextReader

OK, SOME, UNUSABLE = 0, 3, 1
NOTES_VERSION = "1.0.0"
SCALE = 0.6  # of the photo at full resolution: 1200 px to the metre of print
TILE, STEP = 960, 760
CORNER = 0.25  # of the side
INK = 60  # grey: nothing on the ground is as dark as the pen
NUMBER = re.compile(r"(?<!\d)\d{4,6}(?!\d)")
Gray = NDArray[np.uint8]


def _ink(gray: Gray) -> Gray:
    """Only the thin dark strokes, on white."""
    shape = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))
    hat = np.where(gray < INK, cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, shape), 0)
    soft = cv2.GaussianBlur(np.asarray(hat, np.uint8), (0, 0), 1)
    top = max(1, int(soft.max()))
    return np.asarray(255 - np.rint(soft * (255.0 / top)), np.uint8)


def _passes(gray: Gray) -> Iterable[tuple[Gray, bool]]:
    """The images to read: two treatments, each straight and turned a quarter clockwise."""
    for image in (cv2.createCLAHE(2, (8, 8)).apply(gray), _ink(gray)):
        small = cv2.resize(image, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
        yield np.asarray(small, np.uint8), False
        yield np.asarray(cv2.rotate(small, cv2.ROTATE_90_CLOCKWISE), np.uint8), True


def _tiles(image: Gray, corners: bool) -> Iterable[tuple[int, int, Gray]]:
    rows, cols = image.shape
    if corners:
        high, wide = int(rows * CORNER), int(cols * CORNER)
        places = [(y, x) for y in (0, rows - high) for x in (0, cols - wide)]
    else:
        high = wide = TILE
        places = [(y, x) for y in range(0, max(1, rows - TILE + STEP), STEP)
                  for x in range(0, max(1, cols - TILE + STEP), STEP)]  # fmt: skip
    for y, x in places:
        tile = image[y : y + high, x : x + wide]
        if min(tile.shape) >= 100:
            yield x, y, np.ascontiguousarray(tile)


def _upright(lines: list[tuple[Line, float, float]]) -> bool:
    """Whether the photo lies the right way up, by what its level lines read best."""
    level = [one for one, _, _ in lines if not one.side]
    return sum(one.score for one in level) >= sum(one.turned_score for one in level)


def read_photo(gray: Gray, reader: TextReader, corners: bool) -> list[dict[str, Any]]:
    """Every reading: the text, how sure, and the middle of it in pixels of the photo."""
    found: list[tuple[Line, float, float]] = []
    rows = gray.shape[0] * SCALE
    for image, turned in _passes(gray):
        for left, top, tile in _tiles(image, corners):
            for one in reader.read(tile):
                x, y = one.x + left, one.y + top
                if turned:  # back to the photo; what is level there stands on its side here
                    x, y = y, rows - x
                    one = Line(one.text, one.score, one.turned, one.turned_score,
                               not one.side, one.x, one.y)  # fmt: skip
                found.append((one, x / SCALE, y / SCALE))
    straight = _upright(found)
    readings = []
    for one, x, y in found:
        first = straight if not one.side else one.score >= one.turned_score
        text, score = (one.text, one.score) if first else (one.turned, one.turned_score)
        if text.strip():
            place = [round(x, 1), round(y, 1)]
            readings.append({"text": text.strip(), "score": round(score, 3), "at": place})
    return readings


def _gray(path: Path) -> Gray:
    with rasterio.open(path) as source:
        bands = source.read(list(range(1, min(3, source.count) + 1)))
    return np.asarray(np.rint(bands.mean(axis=0)) if len(bands) > 1 else bands[0], np.uint8)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1 << 22):
            digest.update(block)
    return digest.hexdigest()


class Reading:
    """The notes of the photos, one file each, in a folder that is only added to."""

    def __init__(self, reader: TextReader, pack: Mapping[str, str], out: Path) -> None:
        self.reader, self.pack, self.out = reader, pack, out
        self.read, self.kept = 0, 0
        self.problems: dict[str, str] = {}

    def _known(self, path: Path, photo: Mapping[str, Any], whole: bool) -> Any:
        if not path.is_file():
            return None
        document = json.loads(path.read_text(encoding="utf-8"))
        same = document["photo"]["sha256"] == photo["sha256"]
        same = same and document["reader"]["pack_sha256"] == self.pack["pack_sha256"]
        return document if same and (document["whole"] or not whole) else None

    def notes(self, photo: Mapping[str, Any], whole: bool) -> list[dict[str, Any]]:
        """What is written on the photo, read now or before."""
        path = self.out / f"{photo['name']}.json"
        known = self._known(path, photo, whole)
        if known is not None:
            self.kept += 1
            return list(known["readings"])
        source = Path(photo["path"])
        try:
            if _sha256(source) != photo["sha256"]:
                raise OSError("a foto mudou desde o mosaico")
            readings = read_photo(_gray(source), self.reader, not whole)
        except (OSError, RasterioError, cv2.error) as error:
            self.problems[str(photo["name"])] = str(error)
            return []
        told = {k: photo[k] for k in ("name", "sha256", "width", "height")}
        document = {"schema_version": NOTES_VERSION, "photo": told, "reader": dict(self.pack),
                    "whole": whole, "readings": readings}  # fmt: skip
        text = json.dumps(document, indent=1, ensure_ascii=False)
        path.write_text(text + "\n", encoding="utf-8")
        self.read += 1
        return readings


def _numbers(readings: Iterable[Mapping[str, Any]]) -> set[str]:
    return {n for r in readings for n in NUMBER.findall(r["text"].replace(" ", ""))}


def _read_all(reading: Reading, photos: Mapping[str, Any], missing: list[str]) -> None:
    told: set[str] = set()
    for name in missing:
        told |= _numbers(reading.notes(photos[name], whole=True))
    for name in sorted(set(photos) - set(missing)):
        if told & _numbers(reading.notes(photos[name], whole=False)):
            reading.notes(photos[name], whole=True)


def read_file(mosaic: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: adjusted, modelpack, pack_dir, registry, out, threads."""
    try:
        file = mosaic / "mosaico-relativo.json" if mosaic.is_dir() else mosaic
        photos = {p["name"]: p for p in json.loads(file.read_text(encoding="utf-8"))["photos"]}
        adjusted = json.loads(Path(options["adjusted"]).read_text(encoding="utf-8"))
        missing = sorted(r["name"] for r in adjusted["without_suggestion"])
        if not missing:
            return {"ok": True, "read": 0, "missing": []}, OK
        paths = [Path(options[k]) for k in ("modelpack", "pack_dir", "registry")]
        reader, pack = load_reader(paths[0], paths[1], paths[2], int(options.get("threads") or 1))
        out = Path(options["out"])
        out.mkdir(parents=True, exist_ok=True)
        reading = Reading(reader, pack, out)
        _read_all(reading, photos, missing)
    except PackRefused as refused:
        return {"ok": False, "problems": [str(refused)], "verification": refused.report}, UNUSABLE
    except (RecoveryError, ModelUnreadable, RuntimeUnavailable) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = {"ok": not reading.problems, "missing": missing, "read": reading.read,
              "kept": reading.kept, "problems": reading.problems, "written": str(out)}  # fmt: skip
    return report, SOME if reading.problems else OK
