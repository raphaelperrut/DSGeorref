"""The optional OCR engine of the marginal metadata (EPIC-048 Lote 2, REQ-MTD-001).

An engine is anything that reads lines from an 8-bit grey image (`OcrEngine`). The one
here is Tesseract, run as an external program (`tesseract`, never a Python dependency):
page segmentation 6 (one block of text), the languages asked (`por+eng` by default),
TSV output; a line is its words with confidence (Tesseract's 0 to 100, here 0 to 1, the
mean of its words). Without the program, or without a language, the engine is
unavailable and the extraction says so: manual transcription (a review that adds the
fields) still works.

Text along the left and right margins often runs upwards or downwards: a vertical region
is read turned both ways, a horizontal one as it is and upside down, and the reading
with the most confident text (confidence times letters) is kept.
"""

import shutil
import subprocess  # nosec B404: runs the tesseract program, never a shell
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
from numpy.typing import NDArray

from ...domain import marginal as mg

PAGE_SEGMENTATION = "6"
TIMEOUT_S = 120
TURNS = {
    "horizontal": (None, cv2.ROTATE_180),
    "vertical": (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE),
}


class OcrUnavailable(Exception):
    """No engine to read with: the program or a language is missing."""


class OcrFailed(Exception):
    """The engine could not read one image."""


class OcrEngine(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def version(self) -> str: ...

    def read(self, image: NDArray[np.uint8]) -> list[mg.Line]: ...


def _run(argv: list[str]) -> str:
    try:
        done = subprocess.run(  # nosec B603: fixed program found on PATH, no shell
            argv, capture_output=True, text=True, timeout=TIMEOUT_S, check=False
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise OcrFailed(str(error)) from error
    if done.returncode != 0:
        raise OcrFailed(done.stderr.strip()[:300] or f"saída {done.returncode}")
    return done.stdout


def parse_tsv(text: str) -> list[mg.Line]:
    """Tesseract's TSV: the words with confidence, grouped by block, paragraph and line."""
    lines: dict[tuple[str, str, str], list[tuple[str, float]]] = {}
    for row in text.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) != 12 or not cells[11].strip():
            continue
        try:
            confidence = float(cells[10])
        except ValueError:
            continue
        if confidence >= 0:
            lines.setdefault((cells[2], cells[3], cells[4]), []).append((cells[11], confidence))
    return [
        mg.Line(
            " ".join(w for w, _ in words),
            round(sum(c for _, c in words) / len(words) / 100, 4),
        )
        for words in lines.values()
    ]


@dataclass(frozen=True)
class Tesseract:
    binary: str
    languages: str
    version: str
    name: str = "tesseract"

    def read(self, image: NDArray[np.uint8]) -> list[mg.Line]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "regiao.png"
            if not cv2.imwrite(str(path), image):
                raise OcrFailed("não foi possível preparar a imagem")
            argv = [self.binary, str(path), "stdout", "-l", self.languages]
            return parse_tsv(_run([*argv, "--psm", PAGE_SEGMENTATION, "tsv"]))


def tesseract(languages: str = "por+eng") -> Tesseract:
    """The Tesseract program on PATH, with every language asked."""
    binary = shutil.which("tesseract")
    if binary is None:
        raise OcrUnavailable("programa tesseract ausente")
    try:
        number = _run([binary, "--version"]).split()[1]
        known = set(_run([binary, "--list-langs"]).split()[1:])
    except (OcrFailed, IndexError) as error:
        raise OcrUnavailable(f"tesseract inutilizável: {error}") from error
    missing = [lang for lang in languages.split("+") if lang not in known]
    if missing or not languages:
        raise OcrUnavailable(f"idiomas ausentes no tesseract: {', '.join(missing) or '-'}")
    version = f"{number} ({languages}, psm {PAGE_SEGMENTATION})"
    return Tesseract(binary, languages, version)


def best_reading(engine: OcrEngine, image: NDArray[np.uint8], orientation: str) -> list[mg.Line]:
    """The lines of the turn of the image with the most confident text."""

    def score(lines: list[mg.Line]) -> float:
        return sum(line.confidence * sum(c.isalnum() for c in line.text) for line in lines)

    readings = [
        engine.read(image if turn is None else np.ascontiguousarray(cv2.rotate(image, turn)))
        for turn in TURNS[orientation]
    ]
    return max(readings, key=score)
