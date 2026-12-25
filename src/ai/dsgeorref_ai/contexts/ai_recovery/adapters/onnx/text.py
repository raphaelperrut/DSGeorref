"""The reader of what is written on a photo (EPIC-099 Lote 4, ADR-076 D5): PP-OCRv3 in ONNX
Runtime, a detector of lines of text and a recogniser of what each one says.

The detector gives a map of where there is text; each patch of it becomes the smallest
rectangle around it, grown by `GROW` of its area over its perimeter, as the model expects. Each
rectangle is straightened and read, and the characters come from the model's own table. A line
taller than wide is laid down first, and every line is read both ways up. Which one is right is
for the whole photo to say (reading/command.py): upside down, 61959 reads 69619.
"""

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from .runtime import sessions

DETECT, RECOGNISE = "ch_PP-OCRv3_det_infer.onnx", "ch_PP-OCRv3_rec_infer.onnx"
MEAN, SPREAD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
SURE, BOX_SURE, READ_SURE = 0.3, 0.5, 0.5  # of a pixel, of a patch, of what was read
GROW, SHORT_PX, SIDE_PX, STRIDE, TALL, BATCH = 1.6, 3, 736, 32, 48, 6
Gray = NDArray[np.uint8]
Array = NDArray[Any]


@dataclass(frozen=True)
class Line:
    """A line read as it lies and the other way up; `side`: it runs up or down the image."""

    text: str
    score: float
    turned: str
    turned_score: float
    side: bool
    x: float  # the middle of the line, in pixels of the image given
    y: float


def _corners(points: Array) -> tuple[Array, float]:
    """The smallest rectangle around the points, clockwise from its top left corner, and its
    short side."""
    rectangle = cv2.minAreaRect(points)
    corners = np.asarray(cv2.boxPoints(rectangle), np.float32)
    corners = corners[np.argsort(corners[:, 0], kind="stable")]
    left = corners[:2][np.argsort(corners[:2, 1], kind="stable")]
    right = corners[2:][np.argsort(corners[2:, 1], kind="stable")]
    return np.stack([left[0], right[0], right[1], left[1]]), float(min(rectangle[1]))


def _grown(corners: Array) -> Array:
    """The rectangle with every side moved out: what the detector marks is the core of a line."""
    wide = corners[1] - corners[0]
    high = corners[3] - corners[0]
    a, b = float(np.hypot(*wide)), float(np.hypot(*high))
    by = GROW * a * b / (2 * (a + b))
    wide, high = wide / a * by, high / b * by
    out = np.stack([-wide - high, wide - high, wide + high, high - wide])
    return np.asarray(corners + out, np.float32)


def boxes(chance: Array, size: tuple[int, int]) -> list[Array]:
    """The lines in the detector's map (rows x columns of 0..1), in an image of `size`."""
    rows, cols = chance.shape
    marked = cv2.dilate(np.asarray(chance > SURE, np.uint8), np.ones((2, 2), np.uint8))
    patches, _ = cv2.findContours(marked, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    limit = np.array([size[0], size[1]], np.float32)
    found = []
    for patch in patches:
        corners, short = _corners(patch)
        if short < SHORT_PX:
            continue
        x, y, w, h = cv2.boundingRect(corners)
        x, y = max(0, x), max(0, y)
        inside = np.zeros((h, w), np.uint8)
        cv2.fillPoly(inside, [np.asarray(corners - [x, y], np.int32)], 1)
        window = chance[y : y + h, x : x + w]
        if cv2.mean(window, inside[: window.shape[0], : window.shape[1]])[0] < BOX_SURE:
            continue
        grown = _grown(corners) / [cols, rows] * limit
        found.append(np.asarray(np.clip(grown, 0, limit - 1), np.float32))
    return found


def _strip(image: Array, corners: Array) -> tuple[Array, bool]:
    """The line straightened, and whether it stood on its side and was laid down."""
    wide = int(max(np.hypot(*(corners[0] - corners[1])), np.hypot(*(corners[2] - corners[3]))))
    high = int(max(np.hypot(*(corners[0] - corners[3])), np.hypot(*(corners[1] - corners[2]))))
    wide, high = max(1, wide), max(1, high)
    flat = np.array([[0, 0], [wide, 0], [wide, high], [0, high]], np.float32)
    matrix = cv2.getPerspectiveTransform(corners, flat)
    strip = cv2.warpPerspective(image, matrix, (wide, high), flags=cv2.INTER_CUBIC,
                                borderMode=cv2.BORDER_REPLICATE)  # fmt: skip
    side = high >= 1.5 * wide
    return (np.rot90(strip) if side else strip), side


def decoded(chances: Array, table: list[str]) -> tuple[str, float]:
    """What a line says (steps x characters): the likeliest at each step, a repeated one once,
    and nothing for the blank, which is the first."""
    best, sure = chances.argmax(axis=1), chances.max(axis=1)
    kept = [k for k, c in enumerate(best) if c and (k == 0 or best[k - 1] != c)]
    text = "".join(table[int(best[k])] for k in kept)
    return text, float(np.mean(sure[kept])) if kept else 0.0


class TextReader:
    """`read` gives the lines of a grey image."""

    def __init__(self, models: dict[str, bytes], threads: int, minimum: str) -> None:
        names = (DETECT, RECOGNISE)
        self.version, built = sessions(models, names, threads, minimum)
        self.detector, self.recogniser = built
        whole = getattr(self.recogniser, "session", self.recogniser)
        table = whole.get_modelmeta().custom_metadata_map["character"].splitlines()
        self.table = ["", *table, " "]
        self.inputs = [getattr(s, "session", s).get_inputs()[0].name for s in built]

    def _where(self, image: Array) -> list[Array]:
        rows, cols = image.shape[:2]
        up = max(1.0, SIDE_PX / min(rows, cols))
        high, wide = (max(STRIDE, round(int(v * up) / STRIDE) * STRIDE) for v in (rows, cols))
        given = cv2.resize(image, (wide, high)).astype(np.float32) / 255
        given = (given - np.array(MEAN, np.float32)) / np.array(SPREAD, np.float32)
        given = given.transpose(2, 0, 1)[None].astype(np.float32)
        return boxes(self.detector.run(None, {self.inputs[0]: given})[0][0, 0], (cols, rows))

    def _said(self, strips: list[Array]) -> list[tuple[str, float]]:
        order = sorted(range(len(strips)), key=lambda k: strips[k].shape[1] / strips[k].shape[0])
        said: dict[int, tuple[str, float]] = {}
        for start in range(0, len(order), BATCH):
            part = order[start : start + BATCH]
            wides = [int(np.ceil(TALL * strips[k].shape[1] / strips[k].shape[0])) for k in part]
            given = np.zeros((len(part), 3, TALL, max(wides)), np.float32)
            for row, (k, wide) in enumerate(zip(part, wides, strict=True)):
                strip = cv2.resize(np.ascontiguousarray(strips[k]), (wide, TALL))
                given[row, :, :, :wide] = strip.transpose(2, 0, 1).astype(np.float32) / 127.5 - 1
            chances = self.recogniser.run(None, {self.inputs[1]: given})[0]
            said |= {k: decoded(chances[row], self.table) for row, k in enumerate(part)}
        return [said[k] for k in range(len(strips))]

    def read(self, gray: Gray) -> list[Line]:
        image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        where = self._where(image)
        strips = [_strip(image, corners) for corners in where]
        ways = [s for s, _ in strips] + [s[::-1, ::-1] for s, _ in strips]
        said = self._said(ways) if ways else []
        lines = []
        for k, corners in enumerate(where):
            first, second = said[k], said[k + len(where)]
            if max(first[1], second[1]) >= READ_SURE:
                x, y = (float(v) for v in corners.mean(axis=0))
                lines.append(Line(*first, *second, strips[k][1], x, y))
        return lines
