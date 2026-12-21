"""`dsgeorref ops relative-mosaic` (EPIC-098 Lote 1, ADR-073, REQ-MOS-001/003/006).

PHOTOS (a folder of photos, or files) --profile FILE --out DIR [--dense]: the relative
mosaic of a set of photos, without georeference. Optional and after the lot: it only reads
the photos and writes in a new folder, so nothing already published changes (REQ-MOS-001).
- every pair of photos is matched; overlaps with enough inliers are the evidence;
- weak bridges are dropped and the graph is cut into components: each component of two or
  more photos is a mosaic of its own; a photo with no overlap is left out with its reason,
  and the others go on;
- each component is aligned globally and judged (residual of every overlap, foldover); a
  component that fails is refused with its reason, the others still built;
- each mosaic is rendered at full resolution with seams (never blended) and its provenance
  per tile, and a preview.
Writes `mosaico-relativo.json` (relative-mosaic 1.0.0) and one folder per mosaic
(`componente-N/mosaico.tif`, `previa.jpg`, and `fontes.tif` with `--dense`). Exit 0 at least
one mosaic, 3 none, 1 unusable input.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.graph import Edge, components, strong
from ..domain.profile import MosaicError, MosaicProfile, parse_profile
from ..domain.quality import judge
from .aligning import Photo, align, pairs, read_photo
from .rendering import full_matrices, preview, render, write_json

SCHEMA_VERSION = "1.1.0"  # 1.1.0: photo paths, regions, materialization (Lote 2)
GB = 1024**3
EXTENSIONS = (".tif", ".tiff", ".png", ".jpg", ".jpeg")
NOTHING, UNUSABLE = 3, 1


def _files(inputs: Sequence[Path]) -> list[Path]:
    found: list[Path] = []
    for item in inputs:
        if item.is_dir():
            found += sorted(p for p in item.iterdir() if p.suffix.lower() in EXTENSIONS)
        elif item.is_file():
            found.append(item)
        else:
            raise MosaicError(f"foto ou pasta inexistente: {item}")
    if len(found) < 2:
        raise MosaicError("o mosaico precisa de ao menos duas fotos")
    if len({p.stem for p in found}) != len(found):
        raise MosaicError("duas fotos com o mesmo nome")
    return found


def _profile(path: Path) -> tuple[MosaicProfile, str]:
    data = path.read_bytes()
    return parse_profile(json.loads(data)), hashlib.sha256(data).hexdigest()


def _edge_row(edge: Edge) -> dict[str, Any]:
    return {"a": edge.a, "b": edge.b, "inliers": edge.inliers}


def _mosaic(
    number: int,
    part: Sequence[str],
    edges: Sequence[Edge],
    by_name: Mapping[str, Photo],
    profile: MosaicProfile,
    out: Path,
    options: Mapping[str, Any],
) -> dict[str, Any]:
    sizes = {n: (float(by_name[n].work[0]), float(by_name[n].work[1])) for n in part}
    root, to_frame = align(part, edges, sizes)
    inside = [e for e in edges if e.a in part and e.b in part]
    quality = judge(inside, to_frame, sizes, profile.max_edge_residual_px)
    entry: dict[str, Any] = {
        "id": f"componente-{number}",
        "photos": list(part),
        "root": root,
        "quality": quality,
    }
    if not quality["passes"]:
        why = (
            f"pior resíduo {quality['residual_max_px']} px"
            if not quality["folded"]
            else (f"fotos dobradas: {', '.join(quality['folded'])}")
        )
        return {**entry, "state": "refused", "reason": f"alinhamento recusado: {why}"}
    folder = out / entry["id"]
    folder.mkdir(parents=True)
    matrices = full_matrices(to_frame, profile.work_scale)
    made = render([by_name[n] for n in part], matrices, profile, folder, options)
    preview(folder / "mosaico.tif", folder / "previa.jpg")
    shift = np.asarray(made["shift"])
    return {
        **entry,
        "state": "built",
        "reason": None,
        "raster": f"{entry['id']}/mosaico.tif",
        "raster_sha256": hashlib.sha256((folder / "mosaico.tif").read_bytes()).hexdigest(),
        "width": made["width"],
        "height": made["height"],
        "to_mosaic": {n: (shift @ matrices[n]).tolist() for n in part},
        "chosen_pixels": made["chosen"],
        "tiles": made["tiles"],
        "regions": made["regions"],
        "dense_sources": f"{entry['id']}/fontes.tif" if options.get("dense") else None,
    }


def _load(
    inputs: Sequence[Path], options: Mapping[str, Any]
) -> tuple[list[Photo], MosaicProfile, str]:
    files = _files(inputs)
    profile, profile_sha = _profile(Path(options["profile"]))
    out = Path(options["out"])
    if out.exists() and any(out.iterdir()):
        raise MosaicError(f"--out precisa ser uma pasta nova ou vazia: {out}")
    return [read_photo(p, profile) for p in files], profile, profile_sha


def relative_mosaic_file(
    inputs: Sequence[Path], options: Mapping[str, Any]
) -> tuple[dict[str, Any], int]:
    """`options`: profile (path), out (path), dense (bool), quota_gb (disk quota, default 50)."""
    out = Path(options["out"])
    try:
        photos, profile, profile_sha = _load(inputs, options)
    except (MosaicError, ValueError, OSError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    out.mkdir(parents=True, exist_ok=True)
    by_name = {p.name: p for p in photos}
    found = pairs(photos, profile)
    kept = strong(found, by_name, profile.min_bridge_inliers)
    parts = components(by_name, kept)
    rendering = {
        "dense": bool(options.get("dense")),
        "quota_bytes": float(options.get("quota_gb") or 50) * GB,
    }
    many = (p for p in parts if len(p) > 1)
    mosaics = [
        _mosaic(k, part, kept, by_name, profile, out, rendering) for k, part in enumerate(many, 1)
    ]
    document = _document(photos, profile, profile_sha, (found, kept), (mosaics, parts))
    write_json(out / "mosaico-relativo.json", document)
    built = [m for m in mosaics if m["state"] == "built"]
    summary = [{k: m[k] for k in ("id", "state", "reason", "photos")} for m in mosaics]
    report = {
        "ok": bool(built),
        "out": str(out),
        "mosaics": summary,
        "left_out": document["left_out"],
    }
    return report, (0 if built else NOTHING)


def _document(
    photos: Sequence[Photo],
    profile: MosaicProfile,
    profile_sha: str,
    edges: tuple[Sequence[Edge], Sequence[Edge]],
    made: tuple[Sequence[dict[str, Any]], Sequence[Sequence[str]]],
) -> dict[str, Any]:
    (found, kept), (mosaics, parts) = edges, made
    return {
        "schema_version": SCHEMA_VERSION,
        "profile": {"id": profile.profile_id, "sha256": profile_sha},
        "materialization": {
            "seams": "nearest_centre",
            "tile_px": profile.tile_px,
            "frame_margin_ratio": profile.frame_margin_ratio,
        },
        "photos": [
            {
                "name": p.name,
                "file": p.path.name,
                "path": str(p.path.resolve()),
                "sha256": p.sha256,
                "width": p.size[0],
                "height": p.size[1],
            }
            for p in photos
        ],
        "pairs": [_edge_row(e) for e in found],
        "weak_bridges_dropped": [_edge_row(e) for e in found if all(e is not k for k in kept)],
        "mosaics": list(mosaics),
        "left_out": [
            {"photo": p[0], "reason": "nenhuma sobreposição com evidência suficiente"}
            for p in parts
            if len(p) == 1
        ],
    }
