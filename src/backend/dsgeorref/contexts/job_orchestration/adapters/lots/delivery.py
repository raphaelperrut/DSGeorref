"""What a finished lot delivered, read from its output folder `entrega` (EPIC-034, ADR-085).

`fotos.json` says every photo of the lot; `fotos.geojson`, how good each one is; and
`contorno.geojson`, where they all are and in which sheets. Nothing here is written, and a
folder that was moved or deleted is told as that.
"""

import os
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from .output import _document

FOLDER, TABLE, QUALITY = "entrega", "fotos.json", "fotos.geojson"
OUTLINE, DOCUMENT = "contorno.geojson", "pacote.json"
STATES = {"accepted": "ready", "reviewable": "review"}
FACTS = {
    "error_m": "p50_m", "error_most_m": "p95_m", "orthophoto": "orthophoto", "pixel_m": "pixel_m",
    "inliers": "inliers", "points": "points", "relief_m": "relief_m",
    "neighbours_m": "neighbours_m", "reference": "reference", "matcher": "matcher",
    "provider": "provider", "acquired": "acquired", "date": "date",
}  # fmt: skip
CHUNK = 1 << 20


def folder(output: str | None) -> Path | None:
    found = Path(output) / FOLDER if output else None
    return found if found is not None and (found / TABLE).is_file() else None


def _facts(where: Path) -> dict[str, Mapping[str, Any]]:
    found = _document(where / QUALITY)
    rows = found.get("features", []) if isinstance(found, dict) else []
    return {r["properties"]["name"]: r["properties"] for r in rows}


def photos(output: str | None) -> list[dict[str, Any]] | None:
    """Every photo of the lot and how it ended; None when the folder is not there."""
    where = folder(output)
    if where is None:
        return None
    found, facts = _document(where / TABLE), _facts(where)
    if not isinstance(found, dict):
        return None
    rows = []
    for photo in found["photos"]:
        known, geo = facts.get(photo["name"], {}), photo["georeferenced"]
        rows.append({
            "name": photo["name"],
            "state": STATES.get(str(known.get("verdict")), "ready") if geo else "none",
            "file": geo["file"] if geo else None,
            "path": geo["path"] if geo else None,
            "original": photo["original"]["file"],
            "original_path": photo["original"]["path"],
            "reason": (photo["reason"] or {}).get("code"),
            **{name: known.get(key) for name, key in FACTS.items()},
        })  # fmt: skip
    return rows


def summary(output: str | None) -> dict[str, Any] | None:
    """For the list of all lots: how many photos there are of each, and where they are."""
    where = folder(output)
    found = _document(where / TABLE) if where else None
    if where is None or not isinstance(found, dict):
        return None
    drawn = _document(where / OUTLINE)
    feature = drawn["features"][0] if isinstance(drawn, dict) and drawn.get("features") else None
    told = feature["properties"] if feature else {}
    return {
        "georeferenced": found["summary"]["georeferenced"],
        "others": found["summary"]["not_georeferenced"],
        "outline": feature["geometry"]["coordinates"] if feature else [],
        "sheets": [s["mi"] for s in told.get("sheets", [])],
        "inom": [s["inom"] for s in told.get("sheets", [])],
    }


def files(output: str | None) -> list[tuple[str, int]] | None:
    """(name inside the folder, bytes) of every file; a link is not of the folder."""
    where = folder(output)
    if where is None:
        return None
    found = []
    for here, _, names in os.walk(where):
        for name in names:
            path = Path(here) / name
            if not path.is_symlink() and path.is_file():
                found.append((path.relative_to(where).as_posix(), path.stat().st_size))
    return sorted(found, key=lambda f: (f[0].count("/"), f[0].lower()))


def originals(output: str | None, came_from: str) -> dict[str, Path]:
    """The photographs of the lot that are still in the folder they came from, by file name."""
    known = {row["original"] for row in photos(output) or [] if row["original"]}
    return {name: Path(came_from) / name for name in sorted(known)
            if (Path(came_from) / name).is_file()}  # fmt: skip


class _Pipe:
    """Where the zip is written: what comes out of it goes away at once, never to the disk."""

    def __init__(self) -> None:
        self.ready = bytearray()

    def write(self, b: bytes, /) -> int:
        self.ready += b
        return len(b)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass

    def take(self) -> bytes:
        taken = bytes(self.ready)
        self.ready.clear()
        return taken


def zipped(items: Sequence[tuple[str, Path]]) -> Iterator[bytes]:
    """The files as one zip, made while it is sent; the images are already compressed."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as made:
        for name, path in items:
            row = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
            with path.open("rb") as source, made.open(row, "w", force_zip64=True) as target:
                while block := source.read(CHUNK):
                    target.write(block)
                    yield pipe.take()
    yield pipe.take()
