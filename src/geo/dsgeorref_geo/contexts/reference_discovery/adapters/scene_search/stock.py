"""What is in the store of scenes, who uses each one, and how one leaves (EPIC-061 Lote 2, ADR-093
D4, D5, REQ-CAC-001).

A scene is in use while a lot that took it still exists: its folder has the file, or is still
there with the order of that lot. `lots` tells where the lots of the system are now, since a
folder may have been moved. A file with another name on the disk is in use too, by whoever it is.
- By itself only what nobody uses leaves, and only to make room (`free`): first what its rights
  record no longer lets be used, then the one used the longest ago.
- In use, one leaves by the order of a person (`drop`): of the store and of the folders of its
  lots, or the disk would not get it back. Nothing else of a lot is touched.

`dsgeorref ops scene-store-free STORE --bytes N [--disk DIR]`: `free`, for the scripts of a lot
that does not fit. Exit 0, with `freed_bytes`, even when there was nothing to free; 1 unusable.
"""

import json
import os
import shutil
import time
from collections.abc import Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import rasterio
from rasterio.warp import transform_bounds

from ...domain.scenes.errors import SceneError
from ...domain.scenes.stored import HEX64, Stored, parse_stored
from .storing import FILES, RECORDS, USES

ORDER = "pedido.json"
PLACES = ("cbers/cenas/*/{}", "cbers/cenas/{}", "cascata*/rodada-*/cenas/{}")
FIRST_SOURCE, EDGE = "cbers4a-wpm-pan", 0.1  # of each side of a scene, which is tilted
ORPHAN_S = 86_400.0  # a file without a record is of a download in progress until then


@dataclass
class Scene:
    scene_id: str
    source_id: str
    attribution: str
    valid_until: str
    files: dict[str, Stored] = field(default_factory=dict)  # by SHA-256
    records: list[Path] = field(default_factory=list)
    used_at: str | None = None
    lots: dict[str, str | None] = field(default_factory=dict)  # folder -> name in the scripts
    elsewhere: bool = False  # some file of it has a name that no known lot explains

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files.values())

    @property
    def idle(self) -> bool:
        return not self.lots and not self.elsewhere


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _order(folder: Path) -> str | None:
    found = _read(folder / ORDER)
    name = found.get("Lote") if isinstance(found, dict) else None
    return name if isinstance(name, str) else None


class Stock:
    def __init__(self, folder: Path, lots: Mapping[str, Path] | None = None) -> None:
        """`lots`: where each lot of the system is now, by its name in the scripts."""
        self.folder, self.known = folder, dict(lots or {})

    def _path(self, stored: Stored) -> Path:
        return self.folder / FILES / stored.sha256 / stored.file

    def _user(self, use: Mapping[str, Any]) -> tuple[Path, str | None] | None:
        """The folder of the lot of a use, while it exists."""
        name, file = use["lot"], Path(use["file"])
        if name in self.known:
            return self.known[name], name
        folder = _lot_of(file)
        if file.is_file() or (name is not None and _order(folder) == name):
            return folder, name
        return None

    def _uses(self, sha256: str) -> Iterator[Mapping[str, Any]]:
        for path in sorted((self.folder / USES / sha256).glob("*.json")):
            use = _read(path)
            if isinstance(use, dict) and {"lot", "file", "at"} <= set(use):
                yield use

    def _look(self, scene: Scene, stored: Stored) -> None:
        for use in self._uses(stored.sha256):
            scene.used_at = max(scene.used_at or use["at"], use["at"])
            if user := self._user(use):
                scene.lots[str(user[0])] = user[1]
        names = self._path(stored).stat().st_nlink - 1
        mine = {p for lot in scene.lots for p in _names(Path(lot), stored, self._path(stored))}
        scene.elsewhere |= names > len(mine)

    def scenes(self) -> list[Scene]:
        """The bands of a scene together; only the files that are there."""
        found: dict[str, Scene] = {}
        for path in sorted((self.folder / RECORDS).glob("*.json")):
            document = _read(path)
            try:
                stored = parse_stored(document, str((document or {}).get("url")))
            except SceneError:
                continue
            if not self._path(stored).is_file():
                continue
            rights = document["rights"]
            scene = found.setdefault(document["scene_id"], Scene(
                document["scene_id"], document["source_id"],
                rights["attribution"], rights["valid_until"]))  # fmt: skip
            scene.files[stored.sha256] = stored
            scene.records.append(path)
            with suppress(OSError):  # it left just now
                self._look(scene, stored)
        return sorted(found.values(), key=lambda s: (-s.size, s.scene_id))

    def drop(self, scene: Scene) -> tuple[int, bool]:
        """(Bytes the disk got back, whether something stayed). Of the lots first: while one of
        their files is open, the one kept stays too, and everything still agrees. Content that
        another scene has as well is not of this one alone, and stays."""
        freed, left = 0, False
        shared = self._told(set(scene.records))
        mine = {sha256: s for sha256, s in scene.files.items() if sha256 not in shared}
        for stored in mine.values():
            kept = self._path(stored)
            for lot in scene.lots:
                for path in _names(Path(lot), stored, kept):
                    left |= not _gone(path)
            if left:
                continue
            with suppress(OSError):
                alone = kept.stat().st_nlink == 1
                kept.unlink()
                freed += stored.size if alone else 0
            left |= kept.exists()
        if not left:
            for record in scene.records:
                left |= not _gone(record)
            for sha256 in mine:
                shutil.rmtree(self.folder / USES / sha256, ignore_errors=True)
                shutil.rmtree(self.folder / FILES / sha256, ignore_errors=True)
        return freed, left

    def idle(self) -> list[Scene]:
        """What may leave by itself, in the order it would."""
        today = datetime.now(UTC).date().isoformat()
        found = [s for s in self.scenes() if s.idle]
        return sorted(found, key=lambda s: (s.valid_until >= today, s.used_at or "", s.scene_id))

    def free(self, wanted: int) -> tuple[int, list[str]]:
        """Makes room for `wanted` bytes, or as much as there is: (bytes, the scenes that left)."""
        freed, gone = self._sweep(), []
        for scene in self.idle():
            if freed >= wanted:
                break
            back, left = self.drop(scene)
            freed += back
            if not left:
                gone.append(scene.scene_id)
        return freed, gone

    def _told(self, but: set[Path] | None = None) -> set[str]:
        """The content the records speak of, without the ones of `but`."""
        paths = set((self.folder / RECORDS).glob("*.json")) - (but or set())
        found = (_read(p) for p in paths)
        return {d["sha256"] for d in found if isinstance(d, dict) and d.get("sha256")}

    def _sweep(self) -> int:
        """Files no record speaks of: a download replaced them, or stopped half way."""
        told, freed = self._told(), 0
        for path in (self.folder / FILES).glob("*/*"):
            with suppress(OSError):
                info = path.stat()
                old = time.time() - max(info.st_mtime, path.parent.stat().st_mtime) > ORPHAN_S
                if HEX64.fullmatch(path.parent.name) and path.parent.name not in told and old:
                    path.unlink()
                    freed += info.st_size if info.st_nlink == 1 else 0
                    path.parent.rmdir()
        return freed


def _lot_of(file: Path) -> Path:
    """The folder of the lot whose scene is `file`, at one of PLACES."""
    flat = file.parent.name == "cenas" and file.parents[1].name == "cbers"
    return file.parents[2 if flat else 3]


def _names(lot: Path, stored: Stored, kept: Path) -> set[Path]:
    """The names the file kept has in the folder of a lot; a copy is the lot's own."""
    found = set()
    for place in PLACES:
        for path in lot.glob(place.format(stored.file)):
            with suppress(OSError):
                if path.samefile(kept):
                    found.add(path)
    return found


def _gone(path: Path) -> bool:
    with suppress(OSError):
        path.unlink(missing_ok=True)
    return not path.exists()


def grounds(store: Path) -> list[tuple[float, float, float, float]]:
    """Where the scenes kept for the first matching are (degrees: west, south, east, north), to
    tell which photos will not need a download. An estimate: the search may choose another."""
    boxes = []
    for scene in Stock(store).scenes() if store.is_dir() else ():
        if scene.source_id != FIRST_SOURCE:
            continue
        for stored in scene.files.values():
            with suppress(OSError, ValueError, rasterio.errors.RasterioError):
                with rasterio.open(store / FILES / stored.sha256 / stored.file) as src:
                    west, south, east, north = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
                dx, dy = (east - west) * EDGE, (north - south) * EDGE
                boxes.append((west + dx, south + dy, east - dx, north - dy))
    return boxes


def free_file(store: Path, wanted: int, disk: Path | None) -> tuple[dict[str, Any], int]:
    try:
        if wanted < 1:
            raise ValueError("--bytes a partir de 1")
        nothing = not store.is_dir()
        if nothing or (disk and os.stat(disk).st_dev != store.stat().st_dev):
            return {"ok": True, "freed_bytes": 0, "scenes": []}, 0
        freed, gone = Stock(store).free(wanted)
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, 1
    return {"ok": True, "freed_bytes": freed, "scenes": gone}, 0
