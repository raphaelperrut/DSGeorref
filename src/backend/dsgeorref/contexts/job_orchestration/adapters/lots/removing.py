"""The folder of a lot on the disk: what it takes, and how it leaves (EPIC-113 Lote 6, ADR-084).

Only the folder the system made for the lot, and only when a person asks for it. It is renamed
first: if something in it is open, the name does not change and nothing is deleted. A folder
that has photographs of any lot inside never leaves.
"""

import contextlib
import json
import os
import shutil
import stat
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.application.lots.ports import Record

from .output import BROUGHT, _document
from .process import IN_USE, REQUEST, held

LEAVING = ".apagando-"


def _long(path: Path) -> Path:
    """Windows only follows an address of more than 260 letters when it begins like this."""
    if os.name == "nt" and path.drive and not str(path).startswith("\\\\?\\"):
        return Path(f"\\\\?\\{path}")
    return path


def measure(output: str | None) -> tuple[int, int] | None:
    """The bytes the folder gives back, and the ones that stay on the disk, of a file with a name
    outside it too, as a scene kept for the next lots (ADR-093). Each file counts once, whatever
    names it has in it. None for a folder that the system did not make, and never deletes
    (ADR-091)."""
    order = _document(Path(output) / REQUEST) if output else None
    if isinstance(order, dict) and order.get(BROUGHT):
        return None
    seen: dict[tuple[int, int], int] = {}
    left: dict[tuple[int, int], int] = {}  # names of each that were not found yet
    for folder, _, names in os.walk(_long(Path(output))) if output else ():
        for name in names:
            try:
                info = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            file = info.st_dev, info.st_ino
            seen[file] = info.st_size
            left[file] = left.get(file, info.st_nlink) - 1
    back = sum(size for file, size in seen.items() if left[file] < 1)
    return back, sum(seen.values()) - back


def _made_for(lot: Record, folder: Path) -> bool:
    """The order the server wrote in it names this very folder; a link is never followed."""
    if folder.is_symlink() or folder.resolve() != folder.absolute():
        return False
    try:
        order = json.loads((folder / REQUEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if order.get(BROUGHT):  # it was there before the lot (ADR-091)
        return False
    return bool(Path(order["Saida"]) == folder and order["Lote"] == f"lote-{lot['id'].hex[-12:]}")


def _writable(retry: Callable[..., Any], path: str, _error: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    retry(path)


def remove(lot: Record, photos: Sequence[str]) -> bool:
    """Whether nothing of the folder is left. `photos`: the folders of the photographs of
    every lot there is."""
    if not lot["output_path"]:
        return True
    folder = Path(lot["output_path"])
    if not folder.exists():
        return True
    if not _made_for(lot, folder) or held(folder / IN_USE):
        return False
    if any(Path(p).is_relative_to(folder) for p in photos):
        return False
    leaving = folder.with_name(f"{LEAVING}{lot['id'].hex}")
    try:
        _long(folder).rename(_long(leaving))
        shutil.rmtree(_long(leaving), onexc=_writable)
    except OSError:
        return False
    with contextlib.suppress(OSError):
        folder.parent.rmdir()  # of the project: only when this was the last one
    return True
