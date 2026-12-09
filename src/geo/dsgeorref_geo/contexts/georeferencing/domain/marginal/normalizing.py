"""Normalize the text of a marginal annotation into a field value (EPIC-048 Lote 1,
REQ-MTD-001). Pure rules, no reading of images: the text comes from a person or an OCR
engine, and a text that does not fit its field is unreadable, never guessed.

- `date`: day first (`12/05/1965`, `12.5.1965`, `12-05-1965`), ISO (`1965-05-12`) or a
  month name, Portuguese or English, with or without the day (`12 MAI 1965`, `MAIO DE
  1965`): `YYYY-MM-DD` or `YYYY-MM`. A two-digit year is unreadable (which century?); no
  year is too early or too late here (no decade is ever a constant, REQ-SCP-001): the
  date must only exist.
- `time`: `10:35`, `10h35`, `10:35:20`: `HH:MM` or `HH:MM:SS`.
- `focal_length_mm`: a number with mm (default), cm or inches (`in`, `"`, `pol`), in mm.
- `altitude_m`: a number with m (default), km or feet (`ft`, `pés`), in metres.
- `scale`: `1:60.000`, `1/60000`, `1 : 25 000`: the denominator, an integer.
- `photo_number`, `roll`, `flight_line`, `project`, `free_text`: the text, trimmed, with
  its spaces collapsed.

Numbers follow the Brazilian habit: a comma is the decimal mark; a dot followed by
exactly three digits separates thousands (`5.000` is 5000, `152.40` is 152.4); with both,
the last one is the decimal mark. In a scale every separator is a thousands separator.
"""

import datetime
import math
import re

from ..homography.errors import GeoreferencingError

IDENTIFIERS = ("photo_number", "roll", "flight_line", "project")
FIELDS = (*IDENTIFIERS, "date", "time", "focal_length_mm", "altitude_m", "scale", "free_text")
LIMITS = {"focal_length_mm": (50.0, 1000.0), "altitude_m": (1.0, 20000.0)}
SCALES = (500, 1_000_000)
TEXT_LIMITS = {"free_text": 500}
MONTHS = {
    **dict.fromkeys(("JAN", "JANEIRO", "JANUARY"), 1),
    **dict.fromkeys(("FEV", "FEB", "FEVEREIRO", "FEBRUARY"), 2),
    **dict.fromkeys(("MAR", "MARCO", "MARÇO", "MARCH"), 3),
    **dict.fromkeys(("ABR", "APR", "ABRIL", "APRIL"), 4),
    **dict.fromkeys(("MAI", "MAY", "MAIO"), 5),
    **dict.fromkeys(("JUN", "JUNHO", "JUNE"), 6),
    **dict.fromkeys(("JUL", "JULHO", "JULY"), 7),
    **dict.fromkeys(("AGO", "AUG", "AGOSTO", "AUGUST"), 8),
    **dict.fromkeys(("SET", "SEP", "SEPT", "SETEMBRO", "SEPTEMBER"), 9),
    **dict.fromkeys(("OUT", "OCT", "OUTUBRO", "OCTOBER"), 10),
    **dict.fromkeys(("NOV", "NOVEMBRO", "NOVEMBER"), 11),
    **dict.fromkeys(("DEZ", "DEC", "DEZEMBRO", "DECEMBER"), 12),
}
NUMBER = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")
UNITS = {
    "focal_length_mm": ((r"cm\b", 10.0), (r"(?:in\b|pol\b|\")", 25.4), (r"mm\b", 1.0)),
    "altitude_m": ((r"km\b", 1000.0), (r"(?:ft\b|p[ée]s\b)", 0.3048), (r"m\b", 1.0)),
}
Value = str | int | float


class Unreadable(GeoreferencingError):
    """The text does not give a value of its field."""


def collapse(raw: str) -> str:
    return " ".join(raw.split())


def number(token: str) -> float:
    """The value of one numeric token, by the Brazilian habit (see the module)."""
    dots, commas = token.count("."), token.count(",")
    if dots and commas:
        decimal = "," if token.rfind(",") > token.rfind(".") else "."
        other = "." if decimal == "," else ","
        return float(token.replace(other, "").replace(decimal, "."))
    if commas:
        return float(token.replace(",", "."))
    if dots == 1 and not re.fullmatch(r"\d{1,3}\.\d{3}", token):
        return float(token)
    return float(token.replace(".", ""))


def measure(name: str, raw: str) -> float:
    """A focal length (mm) or an altitude (m) from its text and unit."""
    found = NUMBER.search(raw)
    if found is None:
        raise Unreadable(f"{name}: nenhum número em {raw!r}")
    rest = raw[found.end() :].strip().lower()
    factor = next((f for unit, f in UNITS[name] if re.match(unit, rest)), 1.0)
    value = round(number(found.group()) * factor, 1)
    low, high = LIMITS[name]
    if not low <= value <= high:
        raise Unreadable(f"{name}: {value} fora de {low} a {high}")
    return value


def scale(raw: str) -> int:
    found = re.search(r"1\s*[:/]\s*(\d{1,3}(?:[.,\s]\d{3})+|\d+)(?![\d.,])", raw)
    if found is None:
        raise Unreadable(f"scale: nenhuma escala 1:N em {raw!r}")
    value = int(re.sub(r"[.,\s]", "", found.group(1)))
    if not SCALES[0] <= value <= SCALES[1]:
        raise Unreadable(f"scale: 1:{value} fora de 1:{SCALES[0]} a 1:{SCALES[1]}")
    return value


def _iso(year: int, month: int, day: int | None) -> str:
    try:
        found = datetime.date(year, month, day or 1)
    except ValueError as error:
        raise Unreadable(f"date: data inexistente ({error})") from error
    return found.isoformat() if day is not None else found.isoformat()[:7]


def date(raw: str) -> str:
    text = collapse(raw).upper()
    if found := re.search(r"\b([1-9]\d{3})-(\d{1,2})(?:-(\d{1,2}))?\b", text):
        day = None if found.group(3) is None else int(found.group(3))
        return _iso(int(found.group(1)), int(found.group(2)), day)
    if found := re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2}|[1-9]\d{3})\b", text):
        if len(found.group(3)) != 4:
            raise Unreadable("date: ano com dois dígitos: qual século?")
        return _iso(int(found.group(3)), int(found.group(2)), int(found.group(1)))
    words = r"\b(?:(\d{1,2})\s*(?:DE\s+)?)?([A-ZÇ]{3,9})\.?\s*(?:DE\s+)?(\d{2}|[1-9]\d{3})\b"
    for found in re.finditer(words, text):
        if found.group(2) in MONTHS:
            if len(found.group(3)) != 4:
                raise Unreadable("date: ano com dois dígitos: qual século?")
            day = None if found.group(1) is None else int(found.group(1))
            return _iso(int(found.group(3)), MONTHS[found.group(2)], day)
    raise Unreadable(f"date: nenhuma data em {raw!r}")


def time(raw: str) -> str:
    found = re.search(r"\b(\d{1,2})\s*[:hH]\s*(\d{2})(?:\s*[:mM]\s*(\d{2}))?", raw)
    if found is None:
        raise Unreadable(f"time: nenhuma hora em {raw!r}")
    parts = [int(p) for p in found.groups() if p is not None]
    if parts[0] > 23 or any(p > 59 for p in parts[1:]):
        raise Unreadable(f"time: hora inexistente em {raw!r}")
    return ":".join(f"{p:02d}" for p in parts)


def text(name: str, raw: str) -> str:
    value = collapse(raw)
    limit = TEXT_LIMITS.get(name, 80)
    if not value or len(value) > limit:
        raise Unreadable(f"{name}: texto vazio ou com mais de {limit} caracteres")
    if name != "free_text" and not any(c.isalnum() for c in value):
        raise Unreadable(f"{name}: sem letra nem algarismo")
    return value


def normalize(name: str, raw: str) -> Value:
    """The value of field `name` from its text; Unreadable when the text does not fit."""
    if name in ("focal_length_mm", "altitude_m"):
        return measure(name, raw)
    if name == "scale":
        return scale(raw)
    if name in ("date", "time"):
        return date(raw) if name == "date" else time(raw)
    if name in (*IDENTIFIERS, "free_text"):
        return text(name, raw)
    raise GeoreferencingError(f"campo desconhecido: {name}")


def check_value(name: str, value: object) -> None:
    """A value given (by a person) for field `name` must be one the rules could give."""
    if name in LIMITS:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise Unreadable(f"{name}: valor deve ser um número")
        low, high = LIMITS[name]
        if not (math.isfinite(value) and low <= value <= high):
            raise Unreadable(f"{name}: {value} fora de {low} a {high}")
    elif name == "scale":
        if type(value) is not int or not SCALES[0] <= value <= SCALES[1]:
            raise Unreadable(f"scale: denominador inteiro de {SCALES[0]} a {SCALES[1]}")
    elif not isinstance(value, str) or normalize(name, value) != value:
        raise Unreadable(f"{name}: valor fora da forma normalizada")
