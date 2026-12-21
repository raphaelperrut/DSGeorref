"""Materializing a relative mosaic tile by tile, out of core (EPIC-098 Lote 2, ADR-073 D4;
REQ-MOS-004, REQ-RMQ-003, REQ-RMR-004, REQ-MOS-005).

The canonical mosaic is virtual: the document (each photo's file, SHA-256 and homography to
the mosaic, the canvas and the seam rule). A raster is a materialization of it, made tile by
tile: for each tile only the photos whose frame reaches it are read, and of each photo only
the window the tile needs (never a whole photo in memory). Each tile is written as soon as it
is done and recorded in `materializacao.json`, so an interrupted run resumes where it stopped
(`resume`). A disk quota is checked before anything is written. Any subset of tiles can be
materialized on demand, and a photo can be left out (`exclude`): the leave-one-out reference
of that photo, made of the others only (REQ-MOS-005).

Provenance is hierarchical: per tile (the stack of photos that cover it and the pixels each
gave) and per region of 4 x 4 tiles; the per-pixel source map only on demand (`dense`).
"""

import json
import math
import warnings
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning
from rasterio.windows import Window

from ..domain.graph import Matrix
from ..domain.profile import MosaicError

warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)  # relative: no CRS
NONE = 65535
REGION = 4  # tiles per region side
SAVE_EVERY = 16
STATE = "materializacao.json"


@dataclass(frozen=True)
class Source:
    name: str
    path: Path
    size: tuple[int, int]  # width, height
    to_mosaic: Matrix  # full-resolution photo pixels -> mosaic pixels


def footprint(source: Source, margin: float) -> tuple[float, float, float, float]:
    width, height = source.size
    m = int(margin * min(width, height))
    box = np.array([[m, m], [width - m, m], [width - m, height - m], [m, height - m]], np.float64)
    moved = cv2.perspectiveTransform(box.reshape(-1, 1, 2), source.to_mosaic).reshape(-1, 2)
    return (
        float(moved[:, 0].min()),
        float(moved[:, 1].min()),
        float(moved[:, 0].max()),
        float(moved[:, 1].max()),
    )


def _window(
    source: Source, u: NDArray[np.float32], v: NDArray[np.float32]
) -> tuple[NDArray[np.uint8], int, int]:
    """The grey of the photo window under the positions (u, v) and its corner (column, row):
    only that window is read, never the whole photo."""
    width, height = source.size
    c0 = max(math.floor(float(u.min())) - 2, 0)
    r0 = max(math.floor(float(v.min())) - 2, 0)
    c1 = min(math.ceil(float(u.max())) + 3, width)
    r1 = min(math.ceil(float(v.max())) + 3, height)
    if c1 <= c0 or r1 <= r0:
        return np.zeros((1, 1), np.uint8), c0, r0
    with rasterio.open(source.path) as src:
        bands = src.read(window=Window(c0, r0, c1 - c0, r1 - r0)).astype(np.float64)
    return np.rint(bands.mean(axis=0)).astype(np.uint8), c0, r0


def _tile(
    sources: Sequence[Source], box: tuple[int, int, int, int], margin: float
) -> tuple[NDArray[np.uint8], NDArray[np.uint16], set[str]]:
    """Pixels, chosen source index and the stack of a tile (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    gx, gy = np.meshgrid(np.arange(x0, x1, dtype=np.float64), np.arange(y0, y1, dtype=np.float64))
    best = np.zeros(gx.shape, np.float32)
    out = np.zeros(gx.shape, np.uint8)
    label = np.full(gx.shape, NONE, np.uint16)
    stack: set[str] = set()
    for index, source in enumerate(sources):
        mi = np.linalg.inv(source.to_mosaic)
        z = mi[2, 0] * gx + mi[2, 1] * gy + mi[2, 2]
        u = ((mi[0, 0] * gx + mi[0, 1] * gy + mi[0, 2]) / z).astype(np.float32)
        v = ((mi[1, 0] * gx + mi[1, 1] * gy + mi[1, 2]) / z).astype(np.float32)
        width, height = source.size
        m = int(margin * min(width, height))
        weight = np.minimum.reduce([u - m, (width - m) - u, v - m, (height - m) - v])
        covers = (weight > 0) & (z > 0)
        if not covers.any():
            continue
        stack.add(source.name)
        chosen = covers & (weight > best)
        if not chosen.any():
            continue
        image, c0, r0 = _window(source, u[chosen], v[chosen])
        value = cv2.remap(image, u - c0, v - r0, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
        best[chosen] = weight[chosen]
        out[chosen] = np.maximum(value[chosen], 1)
        label[chosen] = index
    return out, label, stack


def _state(out: Path, resume: bool) -> dict[str, Any]:
    path = out / STATE
    if path.exists():
        if not resume:
            raise MosaicError(f"materialização já começada em {out}: use resume")
        return dict(json.loads(path.read_text(encoding="utf-8")))
    return {"done": {}}


def _save(out: Path, state: Mapping[str, Any]) -> None:
    (out / STATE).write_text(json.dumps(state), encoding="utf-8")


def _meta(width: int, height: int, dtype: str, nodata: int) -> dict[str, Any]:
    return {
        "driver": "GTiff",
        "width": width,
        "height": height,
        "count": 1,
        "dtype": dtype,
        "nodata": nodata,
        "tiled": True,
        "blockxsize": 512,
        "blockysize": 512,
        "compress": "deflate",
        "BIGTIFF": "IF_SAFER",
    }


def _open(path: Path, meta: Mapping[str, Any]) -> Any:
    return rasterio.open(path, "r+") if path.exists() else rasterio.open(path, "w", **meta)


def regions(tiles: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Provenance per region of REGION x REGION tiles (the level above the tiles)."""
    found: dict[tuple[int, int], dict[str, Any]] = {}
    for tile in tiles:
        key = (tile["tile"][0] // REGION, tile["tile"][1] // REGION)
        entry = found.setdefault(key, {"stack": set(), "chosen": {}, "tiles": 0})
        entry["stack"] |= set(tile["stack"])
        entry["tiles"] += 1
        for name, count in tile["chosen"].items():
            entry["chosen"][name] = entry["chosen"].get(name, 0) + count
    return [
        {
            "region": list(k),
            "tiles": v["tiles"],
            "stack": sorted(v["stack"]),
            "chosen": dict(sorted(v["chosen"].items())),
        }
        for k, v in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]


def _todo(canvas: tuple[int, int], tile: int, wanted: Any) -> tuple[list[Any], list[Any]]:
    width, height = canvas
    every = [
        (tx, ty)
        for ty in range((height + tile - 1) // tile)
        for tx in range((width + tile - 1) // tile)
    ]
    chosen = None if wanted is None else {tuple(t) for t in wanted}
    return every, [t for t in every if chosen is None or t in chosen]


def _near(
    used: Sequence[Source], feet: Mapping[str, Any], box: tuple[int, int, int, int]
) -> list[Source]:
    return [
        s
        for s in used
        if feet[s.name][2] >= box[0]
        and feet[s.name][0] <= box[2]
        and feet[s.name][3] >= box[1]
        and feet[s.name][1] <= box[3]
    ]


def _one(
    key: tuple[int, int], context: Mapping[str, Any], image: Any, labels: Any
) -> dict[str, Any] | None:
    """Materializes one tile; its provenance (None for an empty tile)."""
    (tx, ty), tile, (width, height) = key, context["tile"], context["canvas"]
    box = (tx * tile, ty * tile, min((tx + 1) * tile, width), min((ty + 1) * tile, height))
    near = _near(context["used"], context["feet"], box)
    pixels, label, stack = _tile(near, box, context["margin"])
    window = Window(box[0], box[1], box[2] - box[0], box[3] - box[1])
    image.write(pixels, 1, window=window)
    if labels is not None:
        full = np.full(label.shape, NONE, np.uint16)
        for k, source in enumerate(near):
            full[label == k] = context["index"][source.name]
        labels.write(full, 1, window=window)
    values, counts = np.unique(label[label != NONE], return_counts=True)
    chosen = {near[int(i)].name: int(c) for i, c in zip(values, counts, strict=True)}
    if not stack:
        return None
    return {
        "tile": [tx, ty],
        "pixels": [box[0], box[1], box[2] - box[0], box[3] - box[1]],
        "stack": sorted(stack),
        "chosen": dict(sorted(chosen.items())),
    }


def _summary(state: Mapping[str, Any], every: Sequence[Any]) -> dict[str, Any]:
    tiles = sorted(
        (v for v in state["done"].values() if v), key=lambda t: (t["tile"][1], t["tile"][0])
    )
    total: dict[str, int] = {}
    for tile in tiles:
        for name, count in tile["chosen"].items():
            total[name] = total.get(name, 0) + count
    complete = all(f"{tx},{ty}" in state["done"] for tx, ty in every)
    return {"tiles": tiles, "regions": regions(tiles), "chosen": total, "complete": complete}


def _context(
    sources: Sequence[Source], canvas: tuple[int, int], options: Mapping[str, Any]
) -> dict[str, Any]:
    """What every tile needs; the disk quota is checked here, before anything is written."""
    width, height = canvas
    if width * height * (3 if options.get("dense") else 1) > float(options["quota_bytes"]):
        raise MosaicError(f"a materialização passa da quota de disco: {width} x {height} px")
    excluded: Collection[str] = set(options.get("exclude") or ())
    used = [s for s in sources if s.name not in excluded]
    margin = float(options["margin"])
    return {
        "tile": int(options["tile_px"]),
        "canvas": canvas,
        "used": used,
        "margin": margin,
        "index": {s.name: i for i, s in enumerate(sources)},
        "feet": {s.name: footprint(s, margin) for s in used},
    }


def materialize(
    sources: Sequence[Source],
    canvas: tuple[int, int],
    options: Mapping[str, Any],
    out: Path,
) -> dict[str, Any]:
    """`options`: tile_px, margin, quota_bytes, and optionally tiles (a collection of
    (tx, ty)), exclude (photo names), dense, resume. Writes `mosaico.tif` (and `fontes.tif`)
    in `out`; returns the provenance of the tiles made so far and whether all are made."""
    width, height = canvas
    dense = bool(options.get("dense"))
    context = _context(sources, canvas, options)
    out.mkdir(parents=True, exist_ok=True)
    state = _state(out, bool(options.get("resume")))
    every, todo = _todo(canvas, int(options["tile_px"]), options.get("tiles"))
    image = _open(out / "mosaico.tif", _meta(width, height, "uint8", 0))
    labels = _open(out / "fontes.tif", _meta(width, height, "uint16", NONE)) if dense else None
    try:
        for count, (tx, ty) in enumerate(todo, 1):
            if f"{tx},{ty}" not in state["done"]:
                state["done"][f"{tx},{ty}"] = _one((tx, ty), context, image, labels)
                if count % SAVE_EVERY == 0:
                    _save(out, state)
        _save(out, state)
        made = _summary(state, every)
        if made["complete"]:
            image.build_overviews([2, 4, 8, 16, 32], Resampling.average)
    finally:
        image.close()
        if labels is not None:
            labels.close()
    return made
