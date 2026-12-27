"""One A4 page of lines, shapes and text as a PDF, with the standard library alone (EPIC-034,
ADR-085). The letters are the Helvetica every reader has, so no font goes in the file.

Measures are in millimetres, from the lower left corner of the page.
"""

import unicodedata
import zlib
from collections.abc import Sequence
from pathlib import Path

A4 = (210.0, 297.0)
MM = 72 / 25.4
PLAIN, BOLD = "F1", "F2"
Point = tuple[float, float]
Colour = tuple[float, float, float]
# Of Helvetica and Helvetica-Bold, in thousandths of the size, from the space to the tilde.
WIDTHS = {
    PLAIN: (
        *(278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278),
        *(556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556),
        *(1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778),
        *(667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556),
        *(333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556),
        *(556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584),
    ),
    BOLD: (
        *(278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278),
        *(556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611),
        *(975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778),
        *(667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556),
        *(333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611),
        *(611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584),
    ),
}


def width(text: str, font: str, size: float) -> float:
    """How wide a text is, in millimetres; a letter with an accent is as wide as without it."""
    letters = unicodedata.normalize("NFD", text)
    seen = [ord(c) - 32 for c in letters if not unicodedata.combining(c)]
    each = WIDTHS[font]
    return sum(each[n] if 0 <= n < len(each) else each[33] for n in seen) * size / 1000 / MM


def _n(value: float) -> str:
    return f"{value * MM:.2f}"


class Page:
    def __init__(self, title: str) -> None:
        self.title, self._drawn = title, ["1 J 1 j"]

    def text(self, at: Point, text: str, size: float, font: str = PLAIN) -> None:
        """Centred on `at`, which is on its line."""
        left = at[0] - width(text, font, size) / 2
        self._drawn.append(
            f"BT 0 g /{font} {size:g} Tf {_n(left)} {_n(at[1])} Td <{_coded(text)}> Tj ET"
        )

    def shape(
        self,
        rings: Sequence[Sequence[Point]],
        line: float,
        *,
        fill: Colour | None = None,
        stroke: Colour = (0.0, 0.0, 0.0),
        clear: bool = False,
    ) -> None:
        """Closed rings, a ring inside another being a hole. `clear` lets what is under it show;
        `line` is in points."""
        self._drawn.append("q" + (" /G1 gs" if clear else ""))
        self._drawn.append(f"{line:g} w " + " ".join(f"{c:g}" for c in stroke) + " RG")
        if fill is not None:
            self._drawn.append(" ".join(f"{c:g}" for c in fill) + " rg")
        for ring in rings:
            steps = [f"{_n(x)} {_n(y)} {'l' if k else 'm'}" for k, (x, y) in enumerate(ring)]
            self._drawn.append(" ".join(steps) + " h")
        self._drawn.append("S Q" if fill is None else "B* Q")

    def within(self, box: tuple[float, float, float, float]) -> None:
        """From here to `out`, nothing is drawn outside of the box (left, bottom, right, top)."""
        left, bottom, right, top = box
        self._drawn.append(
            f"q {_n(left)} {_n(bottom)} {_n(right - left)} {_n(top - bottom)} re W n"
        )

    def out(self) -> None:
        self._drawn.append("Q")

    def write(self, path: Path) -> None:
        drawn = zlib.compress("\n".join(self._drawn).encode("ascii"), 9)
        fonts = " ".join(
            f"/{key} << /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>"
            for key, name in ((PLAIN, "Helvetica"), (BOLD, "Helvetica-Bold"))
        )
        size = " ".join(f"{side * MM:.2f}" for side in A4)
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size}] /Contents 4 0 R /Resources "
            f"<< /Font << {fonts} >> /ExtGState << /G1 << /ca .45 >> >> >> >>".encode(),
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(drawn), drawn),
            f"<< /Title <{_coded(self.title)}> /Producer (DSGeorref) >>".encode(),
        ]
        made, places = b"%PDF-1.4\n", []
        for number, body in enumerate(objects, 1):
            places.append(len(made))
            made += b"%d 0 obj\n%s\nendobj\n" % (number, body)
        table = "".join(f"{place:010d} 00000 n \n" for place in places)
        end = len(objects) + 1
        path.write_bytes(
            made
            + f"xref\n0 {end}\n0000000000 65535 f \n{table}trailer\n<< /Size {end} /Root 1 0 R "
            f"/Info 5 0 R >>\nstartxref\n{len(made)}\n%%EOF\n".encode()
        )


def _coded(text: str) -> str:
    return text.encode("cp1252", "replace").hex()
