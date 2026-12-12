"""Indexing a local mirror (EPIC-058 Lote 2, D1): `build_index(folder, capabilities, class)`.

Every GeoTIFF under the folder becomes a tile of `local-mirror.schema.json` 1.0.0: its
path relative to the folder, its bounds, size and SHA-256. A file that cannot be read,
or has no EPSG code, is left out and reported, and the rest is indexed (one bad tile
never stops the batch). All tiles must share one CRS. Hashing reads every byte once:
for the whole FathomDEM (~40 GB) that is minutes, done once per copy.
"""

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import rasterio
from rasterio.errors import RasterioError

from ...domain.sources import MIRROR_VERSION, SourceError, parse_capabilities, parse_mirror
from ..crs import epsg_of

MANIFEST_NAME = "dsgeorref-mirror.json"
SUFFIXES = (".tif", ".tiff")
CHUNK = 1 << 20


def file_sha256(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _describe(path: Path) -> tuple[str | None, list[float]]:
    with rasterio.open(path) as src:
        wkt = src.crs.to_wkt() if src.crs else None
        bounds = [src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top]
    return epsg_of(wkt), bounds


def _tile(folder: Path, path: Path) -> tuple[dict[str, Any], str]:
    crs, bounds = _describe(path)
    if crs is None:
        raise SourceError("sem código EPSG")
    sha, size = file_sha256(path)
    relative = path.relative_to(folder).as_posix()
    return {
        "tile_id": path.stem,
        "path": relative,
        "bounds": bounds,
        "size_bytes": size,
        "sha256": sha,
    }, crs


def build_index(
    folder: Path, capabilities: Mapping[str, Any], class_id: str
) -> tuple[dict[str, Any], list[str]]:
    """The mirror document and the problems of the files left out."""
    provider = parse_capabilities(capabilities)
    if class_id not in provider.classes:
        raise SourceError(f"classe {class_id} não declarada nas capacidades")
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in SUFFIXES)
    tiles, problems, systems = [], [], set()
    for path in files:
        try:
            tile, crs = _tile(folder, path)
        except (RasterioError, OSError, SourceError) as error:
            problems.append(f"{path.relative_to(folder).as_posix()}: {error}")
            continue
        tiles.append(tile)
        systems.add(crs)
    if not tiles:
        shown = "; ".join(problems[:3]) + (
            f" (e mais {len(problems) - 3})" if len(problems) > 3 else ""
        )
        raise SourceError(f"nenhum GeoTIFF legível na pasta: {shown or 'nenhum .tif encontrado'}")
    if len(systems) != 1:
        raise SourceError(f"tiles em mais de um CRS: {', '.join(sorted(systems))}")
    document = {
        "schema_version": MIRROR_VERSION,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "capabilities": dict(capabilities),
        "class_id": class_id,
        "crs": systems.pop(),
        "tiles": tiles,
    }
    parse_mirror(document)  # what is written must read back
    return document, problems
