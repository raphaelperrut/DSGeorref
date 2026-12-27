"""Where a person says the photos are: a municipality or an MI 1:100,000 sheet (EPIC-033).

A hint for the search, never a limit: the lot is looked for around it first and, when it is not
there, in the whole country. Only the standard library: the server asks this at each typing.
The seats of the municipalities are of github.com/kelvins/municipios-brasileiros (MIT), a copy
of the data of IBGE; the sheets are the grid the triage already uses.
"""

import csv
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
SHEETS, SEATS = DATA / "mi_100k_brasil.gpkg", DATA / "municipios.csv"
SHEET = re.compile(r"(?:mi[\s-]*)?(\d{1,4}(?:-?[a-z])?)", re.IGNORECASE)
MAX_TOLD = 8


@dataclass(frozen=True)
class Region:
    """`label` is how it is shown; `sheets` are the MI the search goes around. When the text
    says more than one place, or none, `sheets` is empty and `others` are what it could be."""

    label: str
    sheets: tuple[str, ...] = ()
    others: tuple[str, ...] = ()


def plain(text: str) -> str:
    """Without accents, capitals or marks: how two people write the same name."""
    letters = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", letters).split())


@cache
def _seats() -> tuple[tuple[str, str, float, float], ...]:
    with SEATS.open(encoding="utf-8", newline="") as file:
        return tuple(
            (r["nome"], r["uf"], float(r["longitude"]), float(r["latitude"]))
            for r in csv.DictReader(file)
        )


@cache
def _sheets() -> tuple[tuple[str, str, float, float, float, float], ...]:
    with sqlite3.connect(f"file:{SHEETS.as_posix()}?mode=ro", uri=True) as db:
        return tuple(
            db.execute(
                "SELECT s.mi, s.inom, r.minx, r.miny, r.maxx, r.maxy FROM mi_100k_brasil s"
                " JOIN rtree_mi_100k_brasil_geom r ON r.id = s.fid ORDER BY s.mi"
            )
        )


def _sheet_at(x: float, y: float) -> str | None:
    """The sheet of a point; by the sea, where the grid has none, the nearest one."""

    def away(sheet: tuple[str, str, float, float, float, float]) -> float:
        _mi, _inom, west, south, east, north = sheet
        return max(west - x, x - east, south - y, y - north, 0.0)

    nearest = min(_sheets(), key=away)
    return nearest[0] if away(nearest) <= 0.5 else None


def _named_sheet(text: str) -> str | None:
    """The sheet whose number or name was written, whatever the case and the hyphens."""
    typed, wanted = SHEET.fullmatch(text.strip()), plain(text)
    number = typed[1].replace("-", "").upper() if typed else None
    for mi, inom, *_box in _sheets():
        if mi.replace("-", "").upper() == number or plain(inom) == wanted:
            return mi
    return None


def region_of(text: str) -> Region:
    """`Piracanjuba, GO`, `piracanjuba`, `2336`, `MI 2336` or a sheet (`SE.22-X-B-V`)."""
    sheet, wanted = _named_sheet(text), plain(text)
    if sheet is not None:
        return Region(f"MI {sheet}", (sheet,))
    named = {(name, uf): (x, y) for name, uf, x, y in _seats()
             if wanted in (plain(name), plain(f"{name} {uf}"))}  # fmt: skip
    if len(named) == 1:
        ((name, uf), (x, y)) = next(iter(named.items()))
        sheet = _sheet_at(x, y)
        return Region(f"{name}, {uf}", (sheet,) if sheet else ())
    if not named and len(wanted) >= 3:  # what was meant, perhaps not written whole
        named = {(n, uf): (x, y) for n, uf, x, y in _seats() if plain(n).startswith(wanted)}
    return Region(text.strip(), others=tuple(f"{n}, {uf}" for n, uf in sorted(named))[:MAX_TOLD])


@cache
def grid() -> dict[str, tuple[int, int]]:
    """Where each sheet is in the grid, in half degrees from the origin: west and south edges."""
    return {mi: (round(2 * west), round(2 * south)) for mi, _inom, west, south, *_ in _sheets()}


@cache
def named_grid() -> dict[str, tuple[int, int, str]]:
    """The same, with the INOM of each sheet."""
    return {mi: (*grid()[mi], inom) for mi, inom, *_ in _sheets()}
