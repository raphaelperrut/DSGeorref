"""The bridge of an old scene to the CBERS-4A of the lot (EPIC-059 Lote 6b, ADR-068 D11-D15).

`bridge_scene(paths, recipe, cbers, area, settings, out)`:
1. the scene's grey by its recipe, in its own pixels (the target of the match, as a photo
   is): a scene with a grid is cut to the photos' area grown by the recipe's buffer; a
   level 1A scene (control points only) is taken whole;
2. the CBERS-4A cut where the scene's own position puts it, grown by `bridge.buffer_m`;
3. the standard initial flow only: matching (the bridge's profile, at a working resolution
   never finer than the scene's), homography, SGV; no neighbours, graph, mosaic, other
   source or orthorectification;
4. accepted by the SGV: the shift between where the scene's own position and the bridge put
   a 5x5 grid of its pixels;
5. the correction only when needed (Lote 6d, D21, `bridge.correct`): a scene without a grid,
   or one whose median shift is more than one pixel, is warped by the homography onto the
   CBERS-4A's CRS, over the photos' area, at the scene's resolution (nodata 0).
Writes `pontes/<asset>.{alvo.tif,candidate.json,verdict.json,json}` and, corrected, the
reference; returns the `reference-bridge` 1.1.0 record and, corrected, what was written.
"""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pyproj
import rasterio
from rasterio.windows import Window

from dsgeorref_geo.contexts.georeferencing.adapters import pipeline
from dsgeorref_geo.contexts.georeferencing.domain import homography
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.positioning import (
    Position,
)
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.preparing import (
    Prepared,
    stretch,
)
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import SceneError
from dsgeorref_geo.contexts.reference_discovery.domain.scenes import bridge as br
from dsgeorref_geo.contexts.reference_discovery.domain.scenes.recipes import Recipe

from ...domain import sgv

Box = tuple[float, float, float, float]
Mapper = Callable[[np.ndarray], np.ndarray]  # scene pixels (n, 2) -> CBERS-4A map (n, 2)
WGS84 = "EPSG:4326"


@dataclass(frozen=True)
class Cbers:
    asset_id: str
    path: Path
    sha256: str
    crs: str


@dataclass(frozen=True)
class BridgeSettings:
    matching: homography.MatchingProfile
    sgv: sgv.SgvProfile


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _to(crs_from: str, crs_to: str) -> pyproj.Transformer:
    return pyproj.Transformer.from_crs(crs_from, crs_to, always_xy=True)


def _grid_mapper(raster: Any, window: Window, crs: str) -> Mapper:
    transform, move = raster.window_transform(window), _to(raster.crs.to_wkt(), crs)

    def mapped(pixels: np.ndarray) -> np.ndarray:
        x, y = transform * (pixels[:, 0], pixels[:, 1])
        return np.column_stack(move.transform(np.asarray(x), np.asarray(y)))

    return mapped


def _gcp_mapper(position: Position, crs: str) -> Mapper:
    """An affine fit of the control points (pixel -> map): the scene's own position."""
    move = _to(WGS84, crs)
    pixels = np.array([(c, r) for c, r, _, _ in position.gcps], float)
    ground = np.column_stack(move.transform(*np.array([(lon, lat) for *_, lon, lat in
                                                         position.gcps], float).T))  # fmt: skip
    design = np.column_stack([pixels, np.ones(len(pixels))])
    coefficients, *_ = np.linalg.lstsq(design, ground, rcond=None)

    def mapped(points: np.ndarray) -> np.ndarray:
        result: np.ndarray = np.column_stack([points, np.ones(len(points))]) @ coefficients
        return result

    return mapped


def _grey(paths: Sequence[Path], recipe: Recipe, window: Window | None) -> np.ndarray:
    total, valid = None, None
    for path, band in zip(paths, recipe.bands, strict=True):
        with rasterio.open(path) as src:
            data = src.read(band.band, window=window, masked=True)
        mask = ~np.ma.getmaskarray(data)
        part = band.weight * data.filled(0).astype(np.float64)
        total = part if total is None else total + part
        valid = mask if valid is None else valid & mask
    if total is None or valid is None:
        raise SceneError("receita sem bandas")
    return stretch(np.where(valid, total, np.nan), recipe)


def _target(scene: Mapping[str, Any], area: Box, cbers: Cbers, out: Path) -> Any:
    """(grey target path, pixels -> CBERS map, width, height, terrain) of the scene's part to
    match. The terrain, the bounding box of its valid pixels, is the useful area an SGV
    profile that measures by the analysis mask asks for: a scene's mask is its data."""
    paths, recipe, position = scene["paths"], scene["recipe"], scene["position"]
    with rasterio.open(paths[0]) as raster:
        if position.kind == "gcps":
            window = Window(0, 0, raster.width, raster.height)
            mapper = _gcp_mapper(position, cbers.crs)
        else:
            grown = _grow(area, recipe.bridge_buffer_m or 0.0, cbers.crs)
            left, bottom, right, top = _to(cbers.crs, raster.crs.to_wkt()).transform_bounds(*grown)
            full = Window(0, 0, raster.width, raster.height)
            window = rasterio.windows.from_bounds(left, bottom, right, top, raster.transform)
            window = window.round_offsets().round_lengths().intersection(full)
            mapper = _grid_mapper(raster, window, cbers.crs)
    image = _grey(paths, recipe, window)
    out.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out, "w", driver="GTiff", width=image.shape[1], height=image.shape[0],
                       count=1, dtype="uint8", nodata=0) as dst:  # fmt: skip
        dst.write(image, 1)
    rows, cols = np.nonzero(image)
    height, width = image.shape
    if not len(rows):
        return out, mapper, width, height, (0.0, 0.0, float(width), float(height))
    terrain = (float(cols.min()), float(rows.min()), float(cols.max() + 1), float(rows.max() + 1))
    return out, mapper, width, height, terrain


def _grow(area: Box, metres: float, crs: str) -> Box:
    """The photos' area (degrees) in the CBERS-4A's CRS, grown by `metres`."""
    left, bottom, right, top = _to(WGS84, crs).transform_bounds(*area, densify_pts=21)
    return (left - metres, bottom - metres, right + metres, top + metres)


def _measure(mapper: Mapper, width: int, height: int, buffer_m: float) -> tuple[Box, float]:
    """The CBERS-4A window where the scene's own position puts it, grown by the buffer, and
    the scene's ground resolution there."""
    corners = mapper(np.array([[0, 0], [width, 0], [width, height], [0, height]], float))
    low, high = corners.min(axis=0) - buffer_m, corners.max(axis=0) + buffer_m
    a, b, _, d = corners
    gsd = float((np.hypot(*(b - a)) / width + np.hypot(*(d - a)) / height) / 2)
    return (float(low[0]), float(low[1]), float(high[0]), float(high[1])), gsd


def _project(matrix: Any, pixels: np.ndarray) -> np.ndarray:
    homogeneous = np.column_stack([pixels, np.ones(len(pixels))]) @ np.asarray(matrix, float).T
    result: np.ndarray = homogeneous[:, :2] / homogeneous[:, 2:3]
    return result


def _warp(target: Path, matrix: Any, box: Box, gsd: float, crs: str, out: Path) -> Prepared:
    """The grey target on the CBERS-4A's CRS over `box`, at `gsd`, through the homography."""
    with rasterio.open(target) as src:
        image = src.read(1)
    width = max(int(np.ceil((box[2] - box[0]) / gsd)), 1)
    height = max(int(np.ceil((box[3] - box[1]) / gsd)), 1)
    cols, rows = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    ground = np.column_stack([box[0] + cols.ravel() * gsd, box[3] - rows.ravel() * gsd])
    pixels = _project(np.linalg.inv(np.asarray(matrix, float)), ground) - 0.5
    map_x = pixels[:, 0].reshape(height, width).astype(np.float32)
    map_y = pixels[:, 1].reshape(height, width).astype(np.float32)
    warped = cv2.remap(image, map_x, map_y, cv2.INTER_LINEAR, borderValue=0)
    transform = rasterio.transform.from_origin(box[0], box[3], gsd, gsd)
    out.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out, "w", driver="GTiff", width=width, height=height, count=1,
                       dtype="uint8", nodata=0, crs=crs, transform=transform,
                       compress="deflate") as dst:  # fmt: skip
        dst.write(warped, 1)
    bounds = (box[0], box[3] - height * gsd, box[0] + width * gsd, box[3])
    return Prepared(crs, gsd, width, height, float((warped > 0).mean()), bounds)


def _match(target: Path, gsd: float, cbers: Cbers, window: Box, settings: BridgeSettings,
           name: str) -> dict[str, Any]:  # fmt: skip
    preparation = settings.matching.preparation
    working = max(preparation.working_gsd_m, gsd)  # never finer than the scene
    matching = replace(settings.matching, preparation=replace(preparation, working_gsd_m=working))
    pair = pipeline.PairInput(
        candidate_id=name,
        target_path=target,
        target_sha256=_sha(target),
        target_gsd_m=gsd,
        reference_path=cbers.path,
        reference_sha256=cbers.sha256,
        frame=homography.MapFrame(cbers.crs),
        window=window,
    )
    candidate, _ = pipeline.georeference_with_gcps(pair, matching, None)
    return homography.candidate_document(candidate)


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _record(scene: Mapping[str, Any], cbers: Cbers, window: Box, settings: BridgeSettings,
            verdict: tuple[str, str | None], gsd: float) -> dict[str, Any]:  # fmt: skip
    profile = settings.matching
    return {
        "scene_id": scene["scene_id"],
        "source_id": scene["source_id"],
        "scene": {
            "file": scene["paths"][0].name,
            "sha256": _sha(scene["paths"][0]),
            "position": scene["position"].kind,
        },
        "cbers": {"asset_id": cbers.asset_id, "sha256": cbers.sha256, "crs": cbers.crs},
        "window": {"crs": cbers.crs, "bounds": [round(v, 3) for v in window]},
        "buffer_m": float(scene["recipe"].bridge_buffer_m or 0.0),
        "matching_profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
            "working_gsd_m": max(profile.preparation.working_gsd_m, gsd),
        },
        "verdict": verdict[0],
        "reason": verdict[1],
    }


def bridge_scene(
    scene: Mapping[str, Any],
    area: Box,
    cbers: Cbers,
    settings: BridgeSettings,
    out: Path,
    reference: Path,
) -> tuple[br.Bridge, Prepared | None]:
    """`scene`: scene_id, source_id, paths, recipe, position, asset (the reference's id);
    `area`: the covered photos' area, degrees, already grown by the recipe's margin. The
    comparison's files go to `out/pontes`; the corrected scene, when the correction is
    applied (D21), to `reference` (else None: the caller prepares it as it is)."""
    folder, name = out / "pontes", scene["asset"]
    target, mapper, width, height, terrain = _target(
        scene, area, cbers, folder / f"{name}.alvo.tif"
    )
    buffer_m = float(scene["recipe"].bridge_buffer_m or 0.0)
    window, gsd = _measure(mapper, width, height, buffer_m)
    candidate = _match(target, gsd, cbers, window, settings, name)
    _write(folder / f"{name}.candidate.json", candidate)
    matrix = candidate.get("homography")
    if candidate.get("status") != "estimated" or matrix is None:
        failure = (candidate.get("failure") or {}).get("code")
        verdict: tuple[str, str | None] = ("not_estimated", br.decide("not_estimated", failure))
    else:
        found = sgv.verify(candidate, settings.sgv, gsd, cbers.crs, None, terrain)
        judged = sgv.verdict_document(found)
        _write(folder / f"{name}.verdict.json", judged)
        verdict = (str(judged["verdict"]), br.decide(str(judged["verdict"])))
    record = _record(scene, cbers, window, settings, verdict, gsd)
    shift = None
    if verdict[0] == "accepted":
        points = np.array(br.sample(width, height), float)
        shift = br.shift([tuple(p) for p in mapper(points)],
                         [tuple(p) for p in _project(matrix, points)])  # fmt: skip
    used, applied, why = br.correct(scene["position"].kind, verdict[0], shift, gsd)
    made, output = None, None
    if applied:
        made = _warp(target, matrix, _grow(area, 0.0, cbers.crs), gsd, cbers.crs, reference)
        output = {"sha256": _sha(reference), "crs": cbers.crs, "gsd_m": round(gsd, 3)}
    record |= {"homography": matrix, "shift_m": shift, "output": output, "applied": applied,
               "used": used, "correction": why}  # fmt: skip
    parsed = br.parse_bridge({"schema_version": br.BRIDGE_VERSION, **record,
                              "accepted": verdict[0] == "accepted"})  # fmt: skip
    _write(folder / f"{name}.json", parsed.document())
    return parsed, made
