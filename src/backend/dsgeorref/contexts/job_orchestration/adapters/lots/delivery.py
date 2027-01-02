"""What a finished lot delivered, read from its output folder `entrega` (EPIC-034, ADR-085).

`fotos.json` says every photo of the lot; `fotos.geojson`, how good each one is; and
`contorno.geojson`, where they all are and in which sheets. Nothing here is written, and a
folder that was moved or deleted is told as that. `standing` says whether this version of the
system opens what is there (EPIC-105, ADR-088).
"""

import hashlib
import os
import re
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.adapters import formats
from dsgeorref.contexts.artifact_provenance.domain.formats import REFUSED
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

from .origin import Origins
from .output import MOSAIC, POSITIONS, _document
from .process import REQUEST

FOLDER, TABLE, QUALITY = "entrega", "fotos.json", "fotos.geojson"
OUTLINE, DOCUMENT = "contorno.geojson", "pacote.json"
STATES = {"accepted": "ready", "reviewable": "review"}
FACTS = {
    "error_m": "p50_m", "error_most_m": "p95_m", "orthophoto": "orthophoto", "pixel_m": "pixel_m",
    "inliers": "inliers", "points": "points", "relief_m": "relief_m",
    "neighbours_m": "neighbours_m", "reference": "reference", "matcher": "matcher",
    "provider": "provider", "acquired": "acquired", "date": "date", "warped": "warped",
    "stretch_pct": "stretch_pct", "worst_m": "worst_m", "unmeasured_pct": "unmeasured_pct",
}  # fmt: skip
CHUNK = 1 << 20
# what is kept of a lot: another number, and every copy is made again (2: origin; 3, 4: SHA-256;
# 5: deformation)
KEPT = "5"
# What the screens open of a lot that ended, from its folder, and the format of each.
OPENED = {
    f"{FOLDER}/{TABLE}": "lot-photos",
    f"{FOLDER}/{DOCUMENT}": "lot-package",
    f"{FOLDER}/{OUTLINE}": "lot-outline",
    "revisao.json": "lot-review",
}
BY_PHOTO = {
    "*_georref.sgv-verdict.json": "sgv-verdict",
    "*_georref.output-grid.json": "output-grid",
    "*_georref*.provenance.json": "provenance",
}


def folder(output: str | None) -> Path | None:
    found = Path(output) / FOLDER if output else None
    return found if found is not None and (found / TABLE).is_file() else None


def standing(output: str | None, *, whole: bool = True) -> str | None:
    """`readable`; `newer`, made by a later version: shown, and nothing is written from it; or
    `refused`. None when the folder is not there. `whole` looks at the files of each photo too,
    and not only at the ones of the lot, which are enough for a list of lots."""
    where = folder(output)
    if where is None:
        return None
    named = {where.parent / path: name for path, name in OPENED.items()}
    if whole:
        named |= {where.parent / POSITIONS: "lot-location"}
        named |= {where.parent / MOSAIC: "relative-mosaic"}
        reports = where / "relatorios"
        named |= {p: name for mask, name in BY_PHOTO.items() for p in reports.glob(mask)}
    return formats.worst(
        formats.standing(name, _document(path)) for path, name in named.items() if path.is_file()
    )


def fingerprint(output: str | None) -> str | None:
    """Changes when what the folder says of the lot changes, or the formats that open here do;
    None when the folder is not there. The files are not read."""
    where = folder(output)
    if where is None:
        return None
    seen = hashlib.sha256(formats.REGISTRY.read_bytes() + KEPT.encode())
    seen.update(f"{where}\n".encode())  # the address of each file is in what is kept
    for name in (*OPENED, f"{FOLDER}/{QUALITY}"):
        try:
            info = (where.parent / name).stat()
            seen.update(f"{name} {info.st_size} {info.st_mtime_ns}\n".encode())
        except OSError:
            seen.update(f"{name} -\n".encode())
    return seen.hexdigest()


def moved(chosen: Path, lot_id: UUID) -> Path:
    """The folder of the lot, in the one someone chose: itself or its `entrega`, whole, with the
    SHA-256 of every file its `pacote.json` lists. What a person added does not matter."""
    whole = chosen.name.lower() == FOLDER and (chosen.parent / REQUEST).is_file()
    output = chosen.parent if whole else chosen
    where = folder(str(output))
    package = _document(where / DOCUMENT) if where else None
    if where is None or not isinstance(package, dict):
        raise LotError("folder_not_of_lot")
    # the cascades of a lot are numbered: lote-0123456789ab-1
    if not re.fullmatch(rf"lote-{lot_id.hex[-12:]}(-\d+)?", str(package.get("lot_id"))):
        raise LotError("folder_not_of_lot")
    try:
        rows = [(str(r["name"]), int(r["bytes"]), str(r["sha256"])) for r in package["files"]]
    except (KeyError, TypeError, ValueError):
        raise LotError("folder_not_of_lot") from None
    for name, size, sha256 in sorted(rows, key=lambda r: r[1]):  # the small ones say it sooner
        if not _is(where / name, where, size, sha256):
            raise LotError("folder_changed", name)
    return output


def _is(path: Path, where: Path, size: int, sha256: str) -> bool:
    try:
        if not path.resolve().is_relative_to(where.resolve()) or path.stat().st_size != size:
            return False
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() == sha256
    except OSError:
        return False


def _facts(where: Path) -> dict[str, Mapping[str, Any]]:
    found = _document(where / QUALITY)
    rows = found.get("features", []) if isinstance(found, dict) else []
    return {
        r["properties"]["name"]: r["properties"] | {"ground": _ground(r.get("geometry"))}
        for r in rows
    }


def _ground(geometry: Any) -> list[float] | None:
    """West, south, east and north of a GeoTIFF."""
    if not isinstance(geometry, dict):
        return None
    ring = geometry["coordinates"][0]
    east, north = [p[0] for p in ring], [p[1] for p in ring]
    return [min(east), min(north), max(east), max(north)]


def facts(output: str | None) -> dict[str, Mapping[str, Any]] | None:
    """By photo, what the verifier and the scripts found out about each GeoTIFF."""
    where = folder(output)
    return None if where is None else _facts(where)


def verdict(output: str | None, name: str) -> Any:
    """The verdict of the verifier on a photo, and the SHA-256 of its file."""
    where = folder(output)
    if where is None or name not in _facts(where):
        return None
    path = where / f"relatorios/{name}_georref.sgv-verdict.json"
    found = _document(path)
    if not isinstance(found, dict):
        return None
    return {**found, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _sums(where: Path) -> dict[str, str]:
    """By name, the SHA-256 of each file, as the package says."""
    package = _document(where / DOCUMENT)
    rows = package.get("files", []) if isinstance(package, dict) else []
    return {row["name"]: row["sha256"] for row in rows}


def photos(output: str | None) -> list[dict[str, Any]] | None:
    """Every photo of the lot and how it ended; None when the folder is not there."""
    where = folder(output)
    if where is None:
        return None
    found, known_of = _document(where / TABLE), _facts(where)
    origins, sums = Origins(where.parent, where), _sums(where)
    if not isinstance(found, dict):
        return None
    rows = []
    for photo in found["photos"]:
        known = known_of.get(photo["name"], {})
        geo = photo["georeferenced"] or photo.get("refused")
        rows.append({
            "name": photo["name"],
            "state": STATES.get(str(known.get("verdict")), "ready") if geo else "none",
            "file": geo["file"] if geo else None,
            "path": str(where / geo["file"]) if geo else None,
            "file_sha256": sums.get(geo["file"]) if geo else None,
            "original": photo["original"]["file"],
            "original_path": photo["original"]["path"],
            "original_sha256": photo["original"].get("sha256"),
            "reason": (photo["reason"] or {}).get("code"),
            "ground": known.get("ground"),
            "origin": origins.of(photo["name"]) if geo else None,
            **{name: known.get(key) for name, key in FACTS.items()},
        })  # fmt: skip
    return rows


def summary(output: str | None) -> dict[str, Any] | None:
    """For the list of all lots: how many photos there are of each, and where they are."""
    where = folder(output)
    found = _document(where / TABLE) if where else None
    if where is None or not isinstance(found, dict):
        return None
    if standing(output, whole=False) == REFUSED:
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


def zipped(items: Sequence[tuple[str, Path | bytes]]) -> Iterator[bytes]:
    """The files as one zip, made while it is sent; the images are already compressed."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as made:
        for name, path in items:
            if isinstance(path, bytes):  # written now, for this zip
                made.writestr(name, path)
                continue
            row = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
            with path.open("rb") as source, made.open(row, "w", force_zip64=True) as target:
                while block := source.read(CHUNK):
                    target.write(block)
                    yield pipe.take()
    yield pipe.take()
