"""The `triagem.gpkg` of the national triage (EPIC-098 Lote 3, EPIC-112 Lote 2): the layers
`candidatas` (the reported sheets), `pegadas` (where the mosaic would fall in each) and
`folhas` (every sheet, with what each search made of it)."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .geopackage import Layer, write_geopackage
from .triage import SIRGAS, Sheet

Fields = tuple[tuple[str, type], ...]


def _rectangle(bounds: Sequence[float]) -> tuple[tuple[float, float], ...]:
    west, south, east, north = bounds
    return ((west, south), (east, south), (east, north), (west, north), (west, south))


def write_layers(
    out: Path,
    by_fid: Mapping[int, Sheet],
    candidates: tuple[Fields, Sequence[Mapping[str, Any]]],
    sheets: tuple[Fields, Sequence[Mapping[str, Any]]],
) -> None:
    """`candidates` and `sheets`: the attributes of the layer and its rows (with `fid`)."""

    def layer(name: str, fields: Fields, rows: Sequence[Mapping[str, Any]]) -> Layer:
        features = tuple(
            (_rectangle(by_fid[r["fid"]]["bounds"]), {k: r[k] for k, _ in fields}) for r in rows
        )
        return Layer(name, "POLYGON", fields, features)

    feet = tuple(
        (
            tuple(map(tuple, c["footprint"] + [c["footprint"][0]])),
            {"position": c["position"], "mi": c["mi"]},
        )
        for c in candidates[1]
        if c.get("footprint")
    )
    (out / "triagem.gpkg").unlink(missing_ok=True)  # a new run replaces its own output
    write_geopackage(
        out / "triagem.gpkg",
        SIRGAS,
        [
            layer("candidatas", *candidates),
            Layer("pegadas", "POLYGON", (("position", int), ("mi", str)), feet),
            layer("folhas", *sheets),
        ],
    )
