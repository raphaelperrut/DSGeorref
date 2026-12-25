"""`dsgeorref ops relative-mosaic-render` (EPIC-098 Lote 2, ADR-073 D4; REQ-MOS-004, MOS-005,
RMQ-003, RMR-004).

MOSAIC (a mosaico-relativo.json, or its folder) --out DIR [--component ID] [--tiles TX,TY ...]
[--without PHOTO] [--resume] [--dense] [--quota-gb N]: a materialization of the canonical,
virtual mosaic, on demand. The document is never changed. The photos are checked against
their SHA-256 first (a changed photo refuses the materialization). Tile by tile, out of core,
under the disk quota; `--resume` continues an interrupted run in the same `--out`; `--tiles`
makes only those tiles. `--without PHOTO` is the leave-one-out reference of that photo, made
of the others only (REQ-MOS-005): a photo matched against it never sees itself, and still has
to estimate its own homography and pass its own SGV like against any reference. Writes
`mosaico.tif` (`fontes.tif` with `--dense`), `materializacao.json` and `referencia.json`.
Exit 0 complete, 3 partial (some tiles still to make), 1 unusable input.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.profile import MosaicError
from .building import GB, sha256_of
from .materializing import Source, materialize
from .reading import read_document

PARTIAL, UNUSABLE = 3, 1


def _component(document: Mapping[str, Any], wanted: str | None) -> Mapping[str, Any]:
    built = [m for m in document["mosaics"] if m["state"] == "built"]
    found = [m for m in built if wanted in (None, m["id"])]
    if not found:
        raise MosaicError(f"nenhum mosaico construído {wanted or ''} no documento".strip())
    return dict(found[0])


def sources(document: Mapping[str, Any], mosaic: Mapping[str, Any]) -> list[Source]:
    """The component's photos, each checked against its SHA-256."""
    photos = {p["name"]: p for p in document["photos"]}
    found = []
    for name in mosaic["photos"]:
        photo = photos[name]
        path = Path(photo["path"])
        if not path.is_file() or sha256_of(path) != photo["sha256"]:
            raise MosaicError(f"a foto {name} mudou ou sumiu desde o mosaico: {path}")
        matrix = np.asarray(mosaic["to_mosaic"][name], np.float64)
        found.append(Source(name, path, (photo["width"], photo["height"]), matrix))
    return found


def non_circular(provenance: Sequence[Mapping[str, Any]], photo: str) -> None:
    """MosaicError when `photo` is in the stack of any tile of a reference meant for it."""
    if any(photo in tile["stack"] for tile in provenance):
        raise MosaicError(f"referência circular: a foto {photo} está no mosaico de referência")


def _tiles(values: Sequence[str] | None) -> list[tuple[int, int]] | None:
    if not values:
        return None
    try:
        return [(int(v.split(",")[0]), int(v.split(",")[1])) for v in values]
    except (ValueError, IndexError) as error:
        raise MosaicError("--tiles espera TX,TY") from error


def render_file(path: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: out, component, tiles, without, resume, dense, quota_gb."""
    out = Path(options["out"])
    try:
        document, file = read_document(path)
        mosaic = _component(document, options.get("component"))
        without = options.get("without")
        if without is not None and without not in mosaic["photos"]:
            raise MosaicError(f"a foto {without} não está no mosaico {mosaic['id']}")
        if not options.get("resume") and out.exists() and any(out.iterdir()):
            raise MosaicError(f"--out precisa ser uma pasta nova ou vazia: {out}")
        found = sources(document, mosaic)
        tiles = _tiles(options.get("tiles"))
        profile = document["materialization"]
        made = materialize(
            found,
            (mosaic["width"], mosaic["height"]),
            {
                "tile_px": profile["tile_px"],
                "margin": profile["frame_margin_ratio"],
                "quota_bytes": float(options.get("quota_gb") or 50) * GB,
                "tiles": tiles,
                "exclude": [without] if without else [],
                "dense": options.get("dense"),
                "resume": options.get("resume"),
            },
            out,
        )
        if without is not None:
            non_circular(made["tiles"], without)
    except (MosaicError, OSError, ValueError, KeyError) as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    reference = {
        "mosaic": str(file.resolve()),
        "mosaic_sha256": sha256_of(file),
        "component": mosaic["id"],
        "without": without,
        "photos_used": [s.name for s in found if s.name != without],
        "complete": made["complete"],
        "tiles": made["tiles"],
        "regions": made["regions"],
    }
    (out / "referencia.json").write_text(
        json.dumps(reference, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report = {
        "ok": True,
        "out": str(out),
        "complete": made["complete"],
        "tiles_made": len(made["tiles"]),
        "without": without,
    }
    return report, (0 if made["complete"] else PARTIAL)
