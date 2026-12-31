"""The collection as a GeoPackage to open in QGIS (EPIC-037, ADR-089 D9): `lotes`, the outline of
each lot, and `fotos`, where each photo is. No image."""

from collections.abc import Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.adapters.geopackage import (
    Area,
    Layer,
    Point,
    write_geopackage,
)

SIRGAS_2000 = 4674
Ring = tuple[Point, ...]
LOTS: tuple[tuple[str, type], ...] = (
    *(("projeto", str), ("lote", str), ("terminado_em", str)),
    *(("georreferenciadas", int), ("sem_georreferencia", int)),
    *(("folhas_mi", str), ("folhas_inom", str), ("pasta", str), ("pasta_no_lugar", str)),
)
PHOTOS: tuple[tuple[str, type], ...] = (
    *(("projeto", str), ("lote", str), ("foto", str), ("situacao", str), ("revisao", str)),
    *(("data", str), ("lugar", str), ("erro_m", float), ("erro_maior_parte_m", float)),
    *(("pixel_m", float), ("ortorretificada", bool), ("referencia", str)),
    *(("data_referencia", str), ("arquivo", str)),
)
COLOURS = {
    "pronta": "#00786e",
    "para revisar": "#d98324",
    "recusada": "#b3382c",
    "sem georreferência": "#7a7a7a",
}


def _closed(ring: Sequence[Sequence[float]]) -> Ring:
    points = tuple((float(p[0]), float(p[1])) for p in ring)
    return points if points[0] == points[-1] else (*points, points[0])


def _inside(point: Point, ring: Ring) -> bool:
    x, y = point
    crossed = False
    for (x1, y1), (x2, y2) in pairwise(ring):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            crossed = not crossed
    return crossed


def _size(ring: Ring) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in pairwise(ring)))


def polygons(rings: Sequence[Sequence[Sequence[float]]]) -> tuple[tuple[Ring, ...], ...]:
    """The outline comes as lines: the ones inside another are its holes, and a piece inside a
    hole is a polygon again."""
    closed = [_closed(ring) for ring in rings]
    around = {k: [j for j, other in enumerate(closed) if j != k and _inside(ring[0], other)]
              for k, ring in enumerate(closed)}  # fmt: skip
    found = {k: [closed[k]] for k, outer in around.items() if len(outer) % 2 == 0}
    for k, outer in around.items():
        if len(outer) % 2:
            nearest = min((j for j in outer if j in found), key=lambda j: _size(closed[j]))
            found[nearest].append(closed[k])
    return tuple(tuple(rings) for rings in found.values())


def _known(row: Mapping[str, Any], fields: Sequence[tuple[str, type]]) -> dict[str, Any]:
    return {name: row[name] for name, _ in fields}


def write(path: Path, lots: Sequence[Mapping[str, Any]]) -> None:
    whole = tuple(
        (Area(polygons(lot["outline"])), _known(lot, LOTS)) for lot in lots if lot["outline"]
    )
    every = [photo for lot in lots for photo in lot["photos"]]
    photos = tuple((_closed(p["outline"]), _known(p, PHOTOS)) for p in every)
    write_geopackage(
        path,
        SIRGAS_2000,
        [
            Layer("lotes", "MULTIPOLYGON", LOTS, whole),
            Layer("fotos", "POLYGON", PHOTOS, photos, ("situacao", COLOURS)),
        ],
    )
