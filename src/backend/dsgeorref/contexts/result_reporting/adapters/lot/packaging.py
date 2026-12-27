"""Writes the packages of a lot (EPIC-102 Lote 2, ADR-078 D4). Each is made beside its place and
only takes it when whole; the one before stays until then, and stays if this one fails.

In a folder, a GeoTIFF is one more name of the delivered file when the disk allows it, so it takes
no room; everything else is a copy, which can be opened and changed without touching the delivery.
On another disk the GeoTIFFs are copied and compared with the SHA-256 their render report gives.
"""

import hashlib
import json
import os
import shutil
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DOCUMENT = "pacote.json"
MAKING, OLD = ".fazendo-", ".antes-"
CHUNK = 1 << 20
STORED = (".jpg", ".tif", ".gpkg")  # already compressed, or not worth the time


@dataclass(frozen=True)
class Item:
    name: str  # where it goes, with `/`
    source: Path | bytes
    sha256: str | None = None  # as a report of the system says it is
    link: bool = False

    @property
    def size(self) -> int:
        return len(self.source) if isinstance(self.source, bytes) else self.source.stat().st_size


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def can_link(sample: Path | None, out: Path) -> bool:
    """Tried, not guessed: the same disk may be of a kind that has no links."""
    if sample is None:
        return False
    probe = out / f"{MAKING}teste"
    try:
        os.link(sample, probe)
    except OSError:
        return False
    probe.unlink()
    return True


def _placed(item: Item, target: Path) -> str:
    """Writes an item and says its SHA-256."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(item.source, bytes):
        target.write_bytes(item.source)
        return hashlib.sha256(item.source).hexdigest()
    if item.link and item.sha256:
        try:
            os.link(item.source, target)
        except OSError:  # copied below
            pass
        else:
            return item.sha256
    shutil.copyfile(item.source, target)
    found = sha256_of(target)
    if item.sha256 and found != item.sha256:
        raise ValueError(f"{item.name} não é o que o relatório dele diz")
    return found


def _folder(items: Sequence[Item], head: Mapping[str, Any], target: Path) -> None:
    files = [{"name": i.name, "bytes": i.size, "sha256": _placed(i, target / i.name)}
             for i in items]  # fmt: skip
    (target / DOCUMENT).write_bytes(_document(head, files))


def _document(head: Mapping[str, Any], files: Sequence[Mapping[str, Any]]) -> bytes:
    text = json.dumps({**head, "files": list(files)}, ensure_ascii=False, indent=1)
    return (text + "\n").encode("utf-8")


def _zip(items: Sequence[Item], head: Mapping[str, Any], target: Path, top: str) -> None:
    files = []
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for item in items:
            raw = item.source if isinstance(item.source, bytes) else item.source.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if item.sha256 and sha != item.sha256:
                raise ValueError(f"{item.name} não é o que o relatório dele diz")
            kind = zipfile.ZIP_STORED if item.name.endswith(STORED[:2]) else zipfile.ZIP_DEFLATED
            archive.writestr(f"{top}/{item.name}", raw, compress_type=kind)
            files.append({"name": item.name, "bytes": len(raw), "sha256": sha})
        archive.writestr(f"{top}/{DOCUMENT}", _document(head, files))


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def clear(out: Path) -> None:
    """What a run that stopped left behind."""
    for left in [*out.glob(f"{MAKING}*"), *out.glob(f"{OLD}*")]:
        _remove(left)


def read_document(path: Path, top: str) -> dict[str, Any] | None:
    """The document of a package there is, if it is whole."""
    try:
        if path.is_dir():
            document = json.loads((path / DOCUMENT).read_text(encoding="utf-8"))
            whole = all((path / f["name"]).is_file() for f in document["files"])
            return dict(document) if whole else None
        with zipfile.ZipFile(path) as archive:
            return dict(json.loads(archive.read(f"{top}/{DOCUMENT}")))
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
        return None


def size_of(path: Path) -> int:
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return path.stat().st_size


def _keep_others(target: Path, making: Path) -> None:
    """What a person put in the folder stays in it; one the system did not make is not touched."""
    try:
        named = json.loads((target / DOCUMENT).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError(f"{target.name} já existe e não foi feita pelo sistema") from None
    known = {DOCUMENT, *(f["name"] for f in named)}
    for path in sorted(p for p in target.rglob("*") if p.is_file()):
        name = path.relative_to(target).as_posix()
        if name not in known and not (making / name).exists():
            (making / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, making / name)


def write(
    items: Sequence[Item], head: Mapping[str, Any], target: Path, most: int | None
) -> tuple[int, bool]:
    """Makes the package and puts it in its place; its size, and whether it was put there (not
    when it passes `most` bytes)."""
    making = target.with_name(f"{MAKING}{target.name}")
    if target.suffix == ".zip":
        _zip(items, head, making, target.stem)
    else:
        making.mkdir(parents=True)
        _folder(items, head, making)
    size = size_of(making)
    if most is not None and size > most:
        _remove(making)
        return size, False
    old = target.with_name(f"{OLD}{target.name}")
    if target.is_dir():
        _keep_others(target, making)
    if target.exists():
        target.rename(old)  # one that is open somewhere stays as it was, and this fails
    making.rename(target)
    _remove(old)
    return size, True
