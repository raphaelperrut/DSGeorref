"""The photos of a lot in the disk of its output folder (EPIC-032, ADR-083).

The scripts use hard links and paths relative to one disk. Photos of another disk are copied
into the lot's own folder before it starts, and that copy goes away when the lot ends. The
folder of the person is only read.
"""

import shutil
from collections.abc import Callable
from pathlib import Path

from dsgeorref.contexts.job_orchestration.application.lots.checking import same_disk
from dsgeorref.contexts.job_orchestration.domain.lots.model import PHOTO

COPY = "copia-das-fotos"
PIECE = 8 * 1024 * 1024


def bring(photos: Path, output: Path, go_on: Callable[[], bool]) -> Path | None:
    """Where the scripts read the photos; None when `go_on` said to stop in the middle."""
    output.mkdir(parents=True, exist_ok=True)
    if same_disk(photos, output):
        return photos
    folder = output / COPY
    folder.mkdir(exist_ok=True)
    for source in sorted(photos.iterdir()):
        if not PHOTO.fullmatch(source.name) or not source.is_file():
            continue
        if not _copied(source, folder / source.name, go_on):
            return None
    return folder


def _copied(source: Path, target: Path, go_on: Callable[[], bool]) -> bool:
    """One photo, whole or not at all; one already copied is not copied again."""
    told = source.stat()
    if target.is_file():
        there = target.stat()
        if (there.st_size, int(there.st_mtime)) == (told.st_size, int(told.st_mtime)):
            return go_on()
    making = target.with_name(f"{target.name}.parcial")
    with source.open("rb") as given, making.open("wb") as made:
        while piece := given.read(PIECE):
            if not go_on():
                return False
            made.write(piece)
    shutil.copystat(source, making)
    making.replace(target)
    return True


def drop(output: Path) -> None:
    folder = output / COPY
    if folder.is_dir() and not folder.is_symlink():
        shutil.rmtree(folder)
