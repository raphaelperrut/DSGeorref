"""The label of the box a lot came from (EPIC-034, ADR-085, asked by the Owner on 2026-12-27): an
A4 page to print and stick on the box of photographs, to find it by the map sheet.

On top, the MI 1:100,000 sheet that holds most of the photos and its INOM; under it, the sheets
around with the outline of all the photos, and that outline in its state. With it goes
`contorno.geojson`, the same for a program to read.
"""

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from importlib import import_module
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .lot_outline import SHEET_DEG, Ring, outline, sheets
from .pdf_page import A4, BOLD, PLAIN, Page, Point, width

PLACES = "dsgeorref_geo.contexts.reference_discovery.adapters.told_places"
VERSION = "1.0.0"
MIDDLE, WIDE = A4[0] / 2, 130.0
GREEN, EDGE, GREY, WHITE = (0.42, 0.8, 0.5), (0.05, 0.42, 0.18), (0.83,) * 3, (1.0,) * 3
SMALL, LINE = 10.5, 7.2  # points of the text in a sheet, millimetres between its two lines
FINE = 0.01  # degrees of the pictures that say where a text fits
Box = tuple[float, float, float, float]  # west, south, east, north; or left, bottom, right, top
View = Callable[[Sequence[float]], Point]


def _view(area: Box, most: tuple[float, float], top: float) -> tuple[View, Box]:
    """How the ground goes into the page: as large as fits, in the middle, down from `top`."""
    west, south, east, north = area
    narrow = math.cos(math.radians((south + north) / 2))
    scale = min(most[0] / ((east - west) * narrow), most[1] / (north - south))
    left = MIDDLE - (east - west) * narrow * scale / 2

    def view(at: Sequence[float]) -> Point:
        return left + (at[0] - west) * narrow * scale, top - (north - at[1]) * scale

    (_, bottom), (right, _) = view((west, south)), view((east, north))
    return view, (left, bottom, right, top)


def _box(rings: Sequence[Sequence[Sequence[float]]]) -> Box:
    xs, ys = ([p[k] for ring in rings for p in ring] for k in (0, 1))
    return min(xs), min(ys), max(xs), max(ys)


def _square(box: Box) -> list[Point]:
    left, bottom, right, top = box
    return [(left, bottom), (right, bottom), (right, top), (left, top)]


def _painted(rings: Sequence[Sequence[Point]], box: Box, step: float) -> Any:
    """The rings as a picture of the box; its first row is the upper one."""
    shape = (max(1, round((box[3] - box[1]) / step)), max(1, round((box[2] - box[0]) / step)))
    lines = [np.array([((x - box[0]) / step, (box[3] - y) / step) for x, y in ring])
             .round().astype(np.int32) for ring in rings]  # fmt: skip
    return cv2.fillPoly(np.zeros(shape, np.uint8), lines, 1)


def _joint(page: Page, rings: list[Ring], main: str, grid: Mapping[str, Any], top: float) -> float:
    """The sheets around the main one, and as many more as the outline needs."""
    west, south, east, north = _box(rings)
    x, y = (SHEET_DEG * half for half in grid[main][:2])
    low = min(x - SHEET_DEG, math.floor(west / SHEET_DEG) * SHEET_DEG)
    high = max(x + 2 * SHEET_DEG, math.ceil(east / SHEET_DEG) * SHEET_DEG)
    down = min(y - SHEET_DEG, math.floor(south / SHEET_DEG) * SHEET_DEG)
    up = max(y + 2 * SHEET_DEG, math.ceil(north / SHEET_DEG) * SHEET_DEG)
    view, box = _view((low, down, high, up), (WIDE, 112.0), top)
    drawn = [[view(p) for p in ring] for ring in rings]
    page.shape(drawn, 1.1, fill=GREEN, stroke=EDGE, clear=True)
    named = {(a, b): (mi, inom) for mi, (a, b, inom) in grid.items()}
    small = min(1.0, 3 * SHEET_DEG / max(high - low, up - down))  # more sheets, smaller letters
    for a in range(round(low / SHEET_DEG), round(high / SHEET_DEG)):
        for b in range(round(down / SHEET_DEG), round(up / SHEET_DEG)):
            corners = view((a * SHEET_DEG, b * SHEET_DEG)), view(((a + 1) * SHEET_DEG,
                                                                  (b + 1) * SHEET_DEG))  # fmt: skip
            cell = (*corners[0], *corners[1])
            page.shape([_square(cell)], 1)
            if (a, b) not in named:
                continue  # the sea, or another country
            mi, inom = named[a, b]
            font, size = BOLD if mi == main else PLAIN, SMALL * small
            at = (cell[0] + cell[2]) / 2, (cell[1] + cell[3]) / 2  # over the photos too
            page.text((at[0], at[1] + LINE * small / 2 - 1.3), f"MI {mi}", size, font)
            page.text((at[0], at[1] - LINE * small / 2 - 1.3), inom, size, font)
    return box[1]


def _lines(name: str, short: str, room: float) -> list[str]:
    """A name in one line, in two or as its two letters, by the room there is."""
    if width(name, PLAIN, 10) <= room:
        return [name]
    parts = name.rsplit(" ", 1)
    if len(parts) == 2 and max(width(p, PLAIN, 10) for p in parts) <= room:
        return parts
    return [short]


def _of(rings: list[Ring], states: Sequence[Mapping[str, Any]]) -> set[str]:
    """The states with some of the photos in them; less than half of a hundredth does not count."""
    here = _box(rings)
    lot = _painted(rings, here, 0.002)
    return {s["uf"] for s in states
            if (_painted(s["rings"], here, 0.002) & lot).sum() > 0.005 * lot.sum()}  # fmt: skip


def _names(page: Page, rings: list[Ring], states: Sequence[Mapping[str, Any]], mine: set[str],
           area: Box, box: Box) -> None:  # fmt: skip
    """Each state is named clear of the photos; Goiás, clear of the DF too."""
    around = cv2.dilate(_painted(rings, area, FINE), np.ones((41, 41), np.uint8))
    capital = _painted([r for s in states if s["uf"] == "DF" for r in s["rings"]], area, FINE)
    view = _view(area, (box[2] - box[0], box[3] - box[1]), box[3])[0]
    scale = (box[3] - box[1]) / (area[3] - area[1])
    for state in states:
        seen = _painted(state["rings"], area, FINE)
        seen &= 1 - around if state["uf"] in mine else 1
        seen &= 1 - capital if state["uf"] == "GO" else 1
        _name(page, state, seen, lambda x, y: view((area[0] + x * FINE, area[3] - y * FINE)), scale)


def _place(page: Page, rings: list[Ring], states: Sequence[Mapping[str, Any]], top: float) -> None:
    """The outline in the state it is in, or in all of them, with the ones beside."""
    mine = _of(rings, states)
    whole = [ring for s in states if s["uf"] in mine for ring in s["rings"]]
    west, south, east, north = _box(whole or rings)
    area = west - 0.7, south - 0.7, east + 0.7, north + 0.7
    view, box = _view(area, (WIDE, top - 14), top)
    page.within(box)
    for state in sorted(states, key=lambda s: (s["uf"] in mine, s["uf"] == "DF")):
        drawn = [[view(p) for p in ring] for ring in state["rings"]]
        page.shape(drawn, 0.9, fill=GREY if state["uf"] in mine else WHITE)
    page.shape([[view(p) for p in r] for r in rings], 0.8, fill=GREEN, stroke=EDGE, clear=True)
    page.out()
    page.shape([_square(box)], 1)
    _names(page, rings, states, mine, area, box)


def _name(page: Page, state: Mapping[str, Any], seen: Any, at: Any, scale: float) -> None:
    """The name of a state in the widest place it has in the picture, by the room there is."""
    far = cv2.distanceTransform(cv2.copyMakeBorder(seen, 1, 1, 1, 1, cv2.BORDER_CONSTANT),
                                cv2.DIST_L2, 5)  # fmt: skip
    row, col = np.unravel_index(int(far.argmax()), far.shape)
    x, y = at(float(col), float(row))
    room = 2 * float(far.max()) * FINE * scale
    if room < 5:  # millimetres: not even two letters
        return
    lines = _lines(state["name"], state["uf"], room * 1.15)
    for k, line in enumerate(lines):
        page.text((x, y - 1.2 + (len(lines) - 1) * 2.1 - k * 4.2), line, 10)


def _states() -> list[dict[str, Any]]:
    path = Path(import_module(PLACES).DATA) / "estados.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [{"uf": r["uf"], "name": r["nome"],
             "rings": [[(x / 100, y / 100) for x, y in ring] for ring in r["aneis"]]}
            for r in rows]  # fmt: skip


def label(final: Path, out: Path, title: str, review: Path | None = None) -> tuple[Path, Path]:
    """Writes in `out`, a new folder, the page (its name has the sheet and the lot) and the
    outline. The photos a person refused (`revisao.json`) are not in the box any more."""
    decided = json.loads(review.read_text(encoding="utf-8"))["photos"] if review else {}
    refused = {name for name, d in decided.items() if d["decision"] == "refused"}
    grid = import_module(PLACES).named_grid()
    rings, seen = outline(final, refused)
    cover = sheets(seen, {mi: place[:2] for mi, place in grid.items()})
    if not cover:
        raise ValueError("as fotos estão fora da grade 1:100.000 do Brasil")
    main, inom = cover[0][0], grid[cover[0][0]][2]
    page = Page(f"MI {main} - {inom}")
    page.text((MIDDLE, 270), page.title, 34, BOLD)
    page.text((MIDDLE, 253), "ARTICULAÇÃO DO PRODUTO", 14, BOLD)
    under = _joint(page, rings, main, grid, 249)
    page.text((MIDDLE, under - 12), "LOCALIZAÇÃO DO PRODUTO", 14, BOLD)
    _place(page, rings, _states(), under - 16)
    out.mkdir(parents=True)
    named = re.sub(r"[^\w.-]+", "_", f"MI_{main}_{title}").strip("_.")[:120]
    paths = out / f"{named}.pdf", out / "contorno.geojson"
    page.write(paths[0])
    told = {
        "type": "FeatureCollection", "name": "contorno", "schema_version": VERSION,
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4674"}},
        "features": [{
            "type": "Feature",
            "properties": {"title": title, "mi": main, "inom": inom, "sheets": [
                {"mi": mi, "inom": grid[mi][2], "part": part} for mi, part in cover]},
            "geometry": {"type": "MultiLineString",
                         "coordinates": [[*ring, ring[0]] for ring in rings]},
        }],
    }  # fmt: skip
    paths[1].write_text(json.dumps(told, ensure_ascii=False) + "\n", encoding="utf-8")
    return paths
