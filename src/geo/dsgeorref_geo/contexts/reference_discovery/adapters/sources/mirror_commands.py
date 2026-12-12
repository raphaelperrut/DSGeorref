"""`dsgeorref ops source-index FOLDER --capabilities FILE --class ID [--out FILE]` and
`dsgeorref ops source-elevation MIRROR --bbox L B R T --crs EPSG:N` (EPIC-058 Lote 2).

`source-index` writes the local mirror index (`local-mirror.schema.json` 1.0.0) of every
GeoTIFF under FOLDER, by default as FOLDER/dsgeorref-mirror.json; files it cannot read
are left out and listed. `source-elevation` reads the elevation of an area through the
mirror and prints what came out: coverage, minimum, maximum, median and relief (between
the 2nd and 98th percentiles) in metres, the tiles used, the time taken and the
provenance. Neither touches the network.
Exit 0 done; 3 done in part (files left out) or refused (rights, CRS, a tile missing or
changed, no coverage); 1 unusable input.
"""

import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np

from ...domain.sources import SourceError
from .elevation import ElevationReader, MirrorRefused
from .indexing import MANIFEST_NAME, build_index

OK, REFUSED, UNUSABLE = 0, 3, 1
SAMPLES = 101


def source_index_file(
    folder: Path, capabilities: Path, class_id: str, out: Path | None = None
) -> tuple[dict[str, Any], int]:
    target = out or folder / MANIFEST_NAME
    try:
        if not folder.is_dir():
            raise SourceError(f"pasta inexistente: {folder}")
        document, problems = build_index(
            folder, json.loads(capabilities.read_text("utf-8")), class_id
        )
        staging = target.with_name(target.name + ".part")
        staging.write_text(json.dumps(document, indent=1, ensure_ascii=False), "utf-8")
        os.replace(staging, target)
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = {
        "ok": not problems,
        "manifest": str(target),
        "crs": document["crs"],
        "tiles": len(document["tiles"]),
        "bytes": sum(t["size_bytes"] for t in document["tiles"]),
        "problems": problems,
    }
    return report, REFUSED if problems else OK


def _stats(values: Any) -> dict[str, float | None]:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return {"min_m": None, "max_m": None, "median_m": None, "relief_p2_p98_m": None}
    low, median, high = np.percentile(finite, [2, 50, 98])
    return {
        "min_m": round(float(finite.min()), 2),
        "max_m": round(float(finite.max()), 2),
        "median_m": round(float(median), 2),
        "relief_p2_p98_m": round(float(high - low), 2),
    }


def source_elevation_file(
    manifest: Path, bounds: list[float], target: str
) -> tuple[dict[str, Any], int]:
    started = time.perf_counter()
    try:
        if len(bounds) != 4 or not (bounds[0] < bounds[2] and bounds[1] < bounds[3]):
            raise SourceError("--bbox deve ser esquerda baixo direita cima")
        reader = ElevationReader(manifest)
        window = reader.window((bounds[0], bounds[1], bounds[2], bounds[3]), target)
    except MirrorRefused as refused:
        return {"ok": False, "refused": refused.code, "problems": [str(refused)]}, REFUSED
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    east, north = np.meshgrid(
        np.linspace(bounds[0], bounds[2], SAMPLES), np.linspace(bounds[1], bounds[3], SAMPLES)
    )
    values = window.sample(east.ravel(), north.ravel())
    return {
        "ok": True,
        "crs": target,
        "bbox": bounds,
        "coverage": round(window.coverage, 4),
        **_stats(values),
        "seconds": round(time.perf_counter() - started, 3),
        "provenance": window.provenance,
    }, OK
