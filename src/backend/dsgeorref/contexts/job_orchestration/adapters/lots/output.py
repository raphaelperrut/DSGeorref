"""What the scripts already left in the output folder of a lot, read while they still run.

Nothing here is written. A file being written, or of a version this system does not open
(EPIC-105), counts as not there; `delivery.standing` is what tells a person about the second.
"""

import json
from collections.abc import Mapping
from functools import lru_cache
from math import cos, radians
from pathlib import Path
from typing import Any

from dsgeorref.contexts.artifact_provenance.adapters.formats import standing
from dsgeorref.contexts.artifact_provenance.domain.formats import REFUSED
from dsgeorref.contexts.job_orchestration.domain.lots.outline import (
    METRES_PER_DEGREE,
    located,
    probable,
)

POSITIONS, MOSAIC = "onde/posicoes.json", "onde/mosaico/mosaico-relativo.json"
SCENES = "cbers/resumo.json"
# the order of the lot; one that was brought (ADR-091) says so, and which cascade delivered
ORDER, BROUGHT, CASCADE = "pedido.json", "Importado", "Cascata"
RENDER, GRID = "_georref.render.json", "_georref.output-grid.json"
WANTED_KM = 16.0  # the side of the square around each photo, the default of `lot-references`
DEFAULT_SIDE = 9000  # pixels, of a photo whose size nobody told


@lru_cache(maxsize=4096)
def _parsed(path: Path, _changed: int, _size: int) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _document(path: Path) -> Any:
    try:
        info = path.stat()
        return _parsed(path, info.st_mtime_ns, info.st_size)
    except (OSError, ValueError):
        return None


def _known(path: Path, name: str) -> Any:
    """The document, when it is one of the format `name` that opens here."""
    found = _document(path)
    return None if standing(name, found) == REFUSED else found


def positions(output: Path) -> dict[str, Any] | None:
    """The places the search found; None before it ends."""
    found = _known(output / POSITIONS, "lot-location")
    return found if isinstance(found, dict) and isinstance(found.get("photos"), list) else None


def area(output: Path) -> list[float] | None:
    """Around the places the search found: where `lot-references` looks for satellite images."""
    try:
        places = (positions(output) or {"photos": []})["photos"]
        north = [float(p["latitude"]) for p in places]
        half = WANTED_KM * 500 / METRES_PER_DEGREE
        wide = [half / cos(radians(y)) for y in north]
        east = [float(p["longitude"]) for p in places]
    except (KeyError, TypeError, ValueError):
        return None
    if not places:
        return None
    pairs = list(zip(east, wide, strict=True))
    return [min(x - w for x, w in pairs), min(north) - half,
            max(x + w for x, w in pairs), max(north) + half]  # fmt: skip


def renders(output: Path) -> dict[str, Path]:
    """name -> the report of the GeoTIFF of each photo, in the newest cascade. While it runs,
    of any of its attempts; when it ends, only of what it delivers."""
    folders = [p for p in output.glob("cascata*") if p.is_dir()]
    if not folders:
        return {}
    order = _document(output / ORDER)
    brought = order.get(CASCADE) if isinstance(order, dict) and order.get(BROUGHT) else None
    newest = max(folders, key=lambda p: (p.name == brought, p.stat().st_ctime))
    final = newest / "entrega/final"
    attempts = [final] if final.is_dir() else [
        *newest.glob("rodada-0/entrega*"), *newest.glob("entrega/*")]  # fmt: skip
    return {
        path.name.removesuffix(RENDER): path
        for folder in attempts
        for path in sorted(folder.glob(f"*{RENDER}"))
    }


def counts(output: Path) -> tuple[int | None, int | None]:
    """Photos with a place, and with a GeoTIFF; None before each begins."""
    found = positions(output)
    begun = next(output.glob("cascata*"), None) is not None
    return len(found["photos"]) if found else None, len(renders(output)) if begun else None


def scenes(output: Path) -> list[Path]:
    """The CBERS images of the lot that are here. The file that names them is only written when
    the last one arrived; one may leave later, by order of a person (ADR-093 D4)."""
    found = _document(output / SCENES)
    named = found.get("references") if isinstance(found, dict) else None
    paths = [Path(str(p)) for p in named] if isinstance(named, list) else []
    return [p for p in paths if p.is_file()]


def _sizes(output: Path) -> dict[str, tuple[int, int]]:
    found = _known(output / MOSAIC, "relative-mosaic")
    rows = found.get("photos", []) if isinstance(found, dict) else []
    return {p["name"]: (int(p["width"]), int(p["height"])) for p in rows}


def _delivered(render: Path, place: Mapping[str, Any] | None) -> Any:
    grid = _known(render.with_name(render.name.replace(RENDER, GRID)), "output-grid")
    x0, dx, _, y0, _, dy = grid["delivery"]["geotransform"]
    box = (x0, y0 + dy * grid["delivery"]["height"], x0 + dx * grid["delivery"]["width"], y0)
    size = int(grid["photo"]["width"]), int(grid["photo"]["height"])
    return located(box, size, place["turn_deg"] if place else None)


def photos(output: Path, gsd_m: float) -> tuple[list[dict[str, Any]], list[str]]:
    """Each photo with its outline, and the names of the ones without a place."""
    try:
        found = positions(output) or {"photos": []}
        places = {p["name"]: p for p in found["photos"]}
        sizes = _sizes(output)
    except (KeyError, TypeError, ValueError):
        return [], []
    shown: dict[str, dict[str, Any]] = {}
    for name, place in places.items():
        size = sizes.get(name, (DEFAULT_SIDE, DEFAULT_SIDE))
        outline = probable(place, size, gsd_m)
        shown[name] = {"name": name, "state": "probable", "outline": outline}
    for name, render in renders(output).items():
        try:
            outline = _delivered(render, places.get(name))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        shown[name] = {"name": name, "state": "georeferenced", "outline": outline}
    left = [str(n) for n in found.get("without_position", []) if n not in shown]
    return [shown[name] for name in sorted(shown)], sorted(left)
