"""The clues of each source (EPIC-054 Lote 2, D2), pure rules on what was read; the
adapters read files and images. A source with nothing to say about a pair gives no clue.

- `sequence`: two file names alike but for their last number, `gap` apart: 1 at gap 1,
  falling to 1/max_gap at the largest gap still a clue; none beyond it. A copy's mark
  before the extension (`Voo-usaf-03709 (2).tif`) is not the photo's number: the plain
  photo and its copy (the same area, other annotations) are a clue of value 1, never the
  same photo.
- `metadata` (the marginal fields read with at least the profile's confidence, EPIC-048):
  a conflict when both photos read a different roll, flight line, project or date; else
  the photo numbers closeness as above, or 0.5 for the same flight line alone, times the
  lowest confidence of the readings used.
- `footprint`: the share of the smaller probable area (the box of an estimated candidate)
  that the other covers, in the same CRS.
- `visual`: the similarity of two thumbnails, measured by an adapter.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .model import Clue

Box = tuple[float, float, float, float]
_LAST_NUMBER = re.compile(r"^(.*?)(\d+)(\D*)$")
_COPY = re.compile(r"\s*\(\d+\)$")  # "photo (2).tif": a copy's mark, not its number
CONFLICTING = ("roll", "flight_line", "project", "date")


@dataclass(frozen=True)
class Reading:
    """One marginal field of a photo: its comparable text and the reading's confidence."""

    text: str
    confidence: float


def closeness(gap: int, max_gap: int) -> float:
    if gap < 1 or gap > max_gap:
        return 0.0
    return round((max_gap - gap + 1) / max_gap, 6)


def _split(name: str) -> tuple[str, int, str, str] | None:
    """Prefix, photo number, suffix and the copy's mark (empty for the plain photo)."""
    stem, dot, extension = name.rpartition(".")
    stem, extension = (stem, dot + extension) if dot else (name, "")
    mark = _COPY.search(stem)
    found = _LAST_NUMBER.match(_COPY.sub("", stem) + extension)
    if found is None:
        return None
    copy = "" if mark is None else mark.group(0).strip()
    return found.group(1).casefold(), int(found.group(2)), found.group(3).casefold(), copy


def sequence_clue(a: str, b: str, max_gap: int) -> Clue | None:
    """`a`, `b`: the file names without folders. A photo and its copy (same number, another
    mark: the same area with other annotations) are a clue of value 1; two photos stay two
    photos whatever their names."""
    first, second = _split(a), _split(b)
    if first is None or second is None or (first[0], first[2]) != (second[0], second[2]):
        return None
    gap = abs(first[1] - second[1])
    if gap == 0 and first[3] != second[3]:
        return Clue("sequence", 1.0, False, "mesmo número, outra cópia")
    value = closeness(gap, max_gap)
    return None if value == 0.0 else Clue("sequence", value, False, f"numeração a {gap}")


def comparable(name: str, value: object) -> str:
    """What two readings of a field are compared by: the number in an identifier (FX 07
    and FAIXA 7 are the same line), else the text in capitals."""
    text = " ".join(str(value).split()).upper()
    digits = re.findall(r"\d+", text)
    if name != "date" and len(digits) == 1:
        return str(int(digits[0]))
    return text


def _conflict(a: Mapping[str, Reading], b: Mapping[str, Reading]) -> str | None:
    for name in CONFLICTING:
        if name in a and name in b:
            x, y = a[name].text, b[name].text
            same = x.startswith(y) or y.startswith(x) if name == "date" else x == y
            if not same:
                return f"{name} {x} e {y}"
    return None


def metadata_clue(a: Mapping[str, Reading], b: Mapping[str, Reading], max_gap: int) -> Clue | None:
    conflict = _conflict(a, b)
    if conflict is not None:
        return Clue("metadata", 0.0, True, conflict)
    numbers = "photo_number" in a and "photo_number" in b
    if numbers and a["photo_number"].text.isdigit() and b["photo_number"].text.isdigit():
        gap = abs(int(a["photo_number"].text) - int(b["photo_number"].text))
        trust = min(a["photo_number"].confidence, b["photo_number"].confidence)
        value = round(closeness(gap, max_gap) * trust, 6)
        return None if value == 0.0 else Clue("metadata", value, False, f"fotos a {gap}")
    if "flight_line" in a and "flight_line" in b:  # same line here: a conflict otherwise
        trust = min(a["flight_line"].confidence, b["flight_line"].confidence)
        return Clue("metadata", round(0.5 * trust, 6), False, "mesma faixa")
    return None


def footprint_clue(a: tuple[str, Box], b: tuple[str, Box]) -> Clue | None:
    if a[0] != b[0]:
        return None
    (_, p), (_, q) = a, b
    width = min(p[2], q[2]) - max(p[0], q[0])
    height = min(p[3], q[3]) - max(p[1], q[1])
    smaller = min((p[2] - p[0]) * (p[3] - p[1]), (q[2] - q[0]) * (q[3] - q[1]))
    if width <= 0 or height <= 0 or smaller <= 0:
        return None
    value = round(min(1.0, width * height / smaller), 6)
    return Clue("footprint", value, False, f"áreas prováveis {value:.0%} sobrepostas")


def visual_clue(similarity: float) -> Clue | None:
    value = round(max(0.0, min(1.0, similarity)), 6)
    return None if value == 0.0 else Clue("visual", value, False, f"miniaturas {value:.2f}")
