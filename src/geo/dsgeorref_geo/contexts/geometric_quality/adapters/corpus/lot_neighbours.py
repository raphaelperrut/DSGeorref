"""`dsgeorref ops lot-neighbours MANIFEST --check FILE --final DIR --out DIR [--root DIR]`
(EPIC-101, ADR-075 D17): the photos already delivered as the reference of the ones that are not.

A city that grew, or land that was cleared, looks nothing like the photo in any satellite
image, but the photo beside it was taken the same day. For each photo of the lot without a
file, the delivered GeoTIFFs that reach the pair's window are put together, without their
printed frames, each pixel from the photo whose centre is nearest, in `referencias/`; and the
manifest gets a pair against it (alternative_manifest.py). From there on it is a round like any
other: `georef-run`, the SGV, the camera and the render.

--check is the last `neighbour-check`, which says who is delivered, and --final where their
files are. The error of the neighbour goes on to the photo, so only what is in the delivery is
used, never a photo that is still a proposal. Exit 0 some pair; 3 none (nothing written); 1
unusable input.
"""

import json
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds

from ...domain import corpus
from .alternative_manifest import Derived, Reference, file_digest
from .checking import corpus_root, load

OK, NONE, UNUSABLE = 0, 3, 1
SOURCE = "vizinhas-entregues"
PIXEL_M = 5.0
FRAME = 0.04  # of the photo's side, all around: the printed marks, the same in every photo
MIN_SHARE = 0.03  # of the window with something to match
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Delivered:
    path: Path
    crs: str
    bounds: Box


def _delivered(final: Path, stem: str) -> Delivered:
    for path in sorted(final.glob(f"{stem}_georref_epsg_*.tif")):
        if path.name.endswith(".validity.tif"):
            continue
        with rasterio.open(path) as source:
            if source.crs is not None and source.crs.is_projected:
                return Delivered(path, source.crs.to_string(), tuple(source.bounds))
    raise corpus.CorpusError(f"{stem}: sem GeoTIFF projetado em {final}")


def _reach(photo: Delivered, crs: str, window: Box) -> bool:
    west, south, east, north = transform_bounds(photo.crs, crs, *photo.bounds)
    return bool(west < window[2] and east > window[0] and south < window[3] and north > window[1])


def _layer(
    photo: Delivered, crs: str, grid: tuple[Any, int, int]
) -> tuple[NDArray[np.uint8], NDArray[np.bool_]]:
    """The photo on the grid, in grey, and where it counts: inside its frame."""
    transform, width, height = grid
    with (
        rasterio.open(photo.path) as source,
        WarpedVRT(source, crs=crs, transform=transform, width=width, height=height,
                  resampling=Resampling.average, add_alpha=True) as view,
    ):  # fmt: skip
        *bands, valid = view.read(out_dtype="float32")
        side = min(source.width, source.height) * abs(source.transform.a)
    margin = 2 * max(1, round(FRAME * side / PIXEL_M)) + 1
    inside = cv2.erode(
        np.asarray(valid > 254, np.uint8), np.ones((margin, margin), np.uint8),
        borderType=cv2.BORDER_REPLICATE,
    )  # fmt: skip
    grey = np.clip(np.rint(np.mean(bands[:3], axis=0)), 1, 255)
    return np.asarray(grey, np.uint8), inside > 0


def _together(photos: Sequence[Delivered], crs: str, window: Box, path: Path) -> float:
    """Writes the reference; the share of the window it covers."""
    west, south, east, north = window
    width, height = (max(1, round(d / PIXEL_M)) for d in (east - west, north - south))
    grid = from_origin(west, north, PIXEL_M, PIXEL_M), width, height
    image = np.zeros((height, width), np.uint8)
    nearest = np.full((height, width), np.inf, np.float32)
    rows, cols = np.mgrid[0:height, 0:width].astype(np.float32)
    for photo in photos:
        grey, inside = _layer(photo, crs, grid)
        if not inside.any():
            continue
        box = transform_bounds(photo.crs, crs, *photo.bounds)
        x = ((box[0] + box[2]) / 2 - west) / PIXEL_M
        y = (north - (box[1] + box[3]) / 2) / PIXEL_M
        far = np.hypot(cols - x, rows - y)
        take = inside & (far < nearest)
        image[take], nearest[take] = grey[take], far[take]
    share = float((image > 0).mean())
    if share < MIN_SHARE:
        return share
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {"driver": "GTiff", "width": width, "height": height, "count": 1, "dtype": "uint8"}
    profile |= {"crs": crs, "transform": grid[0], "nodata": 0, "tiled": True, "compress": "deflate"}
    with rasterio.open(path, "w", **profile) as out:
        out.write(image, 1)
    return share


def _source(document: Mapping[str, Any], photo: Mapping[str, Any]) -> dict[str, Any]:
    """The rights of the photos themselves: it is them."""
    own = next(s for s in document["sources"] if s["source_id"] == photo["source_id"])
    return {
        "kind": own["kind"],
        "provider": "Fotos vizinhas do próprio lote, já georreferenciadas",
        "custodian": own["custodian"],
        "rights": own["rights"],
        "notes": "Referência de mesma época; o erro da vizinha passa para a foto (ADR-075 D17).",
    }


def _pair(
    pair: Mapping[str, Any], photos: Sequence[Delivered], derived: Derived, photo: Mapping[str, Any]
) -> dict[str, Any]:
    """The pair of one photo against the ones around it, or why there is none."""
    where = {"photo_id": photo["asset_id"]}
    own = pair.get("reference_window")
    if own is None:
        return where | {"reason": "a foto não tem posição aproximada"}
    window: Box = tuple(own["bounds"])
    near = [p for p in photos if _reach(p, own["crs"], window)]
    name = f"{photo['asset_id']}-vizinhas"
    path = f"{derived.folder}/referencias/{name}.tif"
    share = _together(near, own["crs"], window, derived.root / path) if near else 0.0
    if share < MIN_SHARE:
        return where | {"reason": "nenhuma foto entregue em volta dela"}
    file = derived.root / path
    ref = Reference(name, SOURCE, path, file_digest(file), file.stat().st_size,
                    own["crs"], PIXEL_M, None, window)  # fmt: skip
    derived.add_source(SOURCE, _source(derived.document, photo))
    derived.add_reference(ref, int(photo["decade"]))
    return where | {
        "pair_id": derived.add_pair(pair, ref),
        "neighbours": len(near),
        "covered": round(share, 3),
    }


def _place(document: Mapping[str, Any], options: Mapping[str, Any], out: Path) -> Path:
    """The root of the corpus, with `out` new and inside it."""
    given = options.get("root")
    parsed = corpus.validate(corpus.parse(document))
    root = corpus_root(parsed, Path(given) if given else None, options.get("env") or {})
    if root is None or root.resolve() not in out.parents:
        raise corpus.CorpusError("--out precisa ficar dentro da raiz do corpus (--root)")
    if out.exists():
        raise corpus.CorpusError(f"{out} já existe")
    return root.resolve()


def _rows(document: Mapping[str, Any], options: Mapping[str, Any], derived: Derived) -> list[Any]:
    """One row for each photo that the check does not have."""
    targets = {a["asset_id"]: a for a in document["assets"] if a["role"] == "target"}
    check = load(Path(options["check"]), "conferência entre vizinhas")
    seen = {str(p["photo_id"]) for p in check["photos"]}
    final = Path(options["final"])
    photos = [_delivered(final, Path(targets[p]["path"]).stem) for p in sorted(seen)]
    rows = []
    for pair in document["pairs"]:
        photo = pair["target_asset_id"]
        if pair["kind"] == "positive" and photo not in seen:
            seen.add(photo)
            rows.append(_pair(pair, photos, derived, targets[photo]))
    return rows


def neighbours_file(manifest: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: check, final, out, root, env."""
    out, began = Path(options["out"]).resolve(), False
    try:
        document = load(manifest, "manifesto")
        root = _place(document, options, out)
        began = True
        derived = Derived(document, root, out.relative_to(root).as_posix())
        rows = _rows(document, options, derived)
        made = [r["pair_id"] for r in rows if "pair_id" in r]
        if made:
            text = json.dumps(derived.checked(), indent=2, ensure_ascii=False)
            (out / "manifest.json").write_text(text + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        if began:
            shutil.rmtree(out, ignore_errors=True)  # new before: nothing half written
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    path = str(out / "manifest.json") if made else None
    report = {"ok": True, "photos": rows, "pairs": made, "manifest": path}
    return report, OK if made else NONE
