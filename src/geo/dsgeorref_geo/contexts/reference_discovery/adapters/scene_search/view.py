"""What the operator opens of a scene search (EPIC-059 Lote 2): `reference-search.gpkg`
(EPSG:4326; layers `fotos`, the areas asked coloured by status; `cenas`, every scene seen
coloured by availability; `escolhidas`, the scenes chosen coloured by source) and
`urls.txt`, the chosen scenes' URLs, the ones that cannot be downloaded as they are
(an account, a block) commented with their availability."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..geopackage import Layer, write_geopackage

SRS = 4326
PHOTO_COLOURS = {
    "covered": "#2e9e44",
    "partial": "#f2c12e",
    "uncovered": "#d7301f",
    "refused": "#7f7f7f",
}
AVAILABILITY_COLOURS = {"available": "#2e9e44", "requires_authorization": "#f28e2b"}
SOURCE_COLOURS = {
    "cbers4a-wpm-pan": "#1f77b4",
    "landsat-tm": "#2ca02c",
    "spot-pan": "#9467bd",
    "landsat-mss": "#8c564b",
    "gls1975": "#e377c2",
}
PHOTO_FIELDS = (("photo_id", str), ("status", str), ("coverage", float), ("step", int))
SCENE_FIELDS = (
    *(("scene_id", str), ("source_id", str), ("datetime", str)),
    *(("cloud", float), ("availability", str), ("url", str)),
)


def _rectangle(bounds: list[float]) -> tuple[tuple[float, float], ...]:
    w, s, e, n = bounds
    return ((w, s), (e, s), (e, n), (w, n), (w, s))


def _photos(document: Mapping[str, Any], request: Mapping[str, Any]) -> tuple[Any, ...]:
    areas = {
        p["photo_id"]: p["area"]["bounds"] for p in request["photos"] if p["area"]["kind"] == "bbox"
    }
    return tuple(
        (
            _rectangle(areas[p["photo_id"]]),
            {
                "photo_id": p["photo_id"],
                "status": p["status"],
                "coverage": float(p["coverage"]),
                "step": -1 if p["step"] is None else int(p["step"]),
            },
        )
        for p in document["photos"]
        if p["photo_id"] in areas
    )


def _scenes(scenes: list[Mapping[str, Any]]) -> tuple[Any, ...]:
    return tuple(
        (
            tuple((float(x), float(y)) for x, y in s["footprint"]),
            {
                "scene_id": s["scene_id"],
                "source_id": s["source_id"],
                "datetime": s["datetime"],
                "cloud": -1.0 if s["cloud"] is None else float(s["cloud"]),
                "availability": s["availability"],
                "url": s["url"],
            },
        )
        for s in scenes
    )


def geopackage(document: Mapping[str, Any], request: Mapping[str, Any], path: Path) -> None:
    chosen = set(document["chosen"])
    picked = [s for s in document["scenes"] if s["scene_id"] in chosen]
    layers = [
        Layer("fotos", "POLYGON", PHOTO_FIELDS, _photos(document, request),
              ("status", PHOTO_COLOURS)),
        Layer("cenas", "POLYGON", SCENE_FIELDS, _scenes(document["scenes"]),
              ("availability", AVAILABILITY_COLOURS)),
        Layer("escolhidas", "POLYGON", SCENE_FIELDS, _scenes(picked),
              ("source_id", SOURCE_COLOURS)),
    ]  # fmt: skip
    write_geopackage(path, SRS, layers)


def urls(document: Mapping[str, Any]) -> str:
    chosen = set(document["chosen"])
    lines = []
    for scene in document["scenes"]:
        if scene["scene_id"] not in chosen:
            continue
        state = scene["availability"]
        lines.append(scene["url"] if state == "available" else f"# {state}: {scene['url']}")
    return "\n".join(lines) + ("\n" if lines else "")
