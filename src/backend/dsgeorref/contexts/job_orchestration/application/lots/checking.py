"""What a new lot would be, before it is made (EPIC-033): the photos of the folder, the disk it
needs and the place it is said to be in. Nothing is written; each part answers on its own, so
the screen says what is wrong beside the right field."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.lots.model import (
    MAX_GSD,
    MIN_GSD,
    MIN_PHOTOS,
    PHOTO,
    WAITING,
    LotError,
)

from .ports import LotAuthorizer, LotUnitOfWork, Record, Surroundings

MAX_ADDRESS, MAX_REGION = 1000, 120


@dataclass(frozen=True)
class LotChecks:
    uow: LotUnitOfWork
    access: LotAuthorizer
    around: Surroundings

    def look(self, credential: Any, project: UUID, given: Mapping[str, Any]) -> Record:
        self.access.authorize(credential, "lot:create", project, mutation=True)
        address, entry = address_of(given)
        folder, problem = None, None
        if address or entry:
            try:
                folder = self._folder(credential, address, entry)
            except LotError as error:
                if error.code not in ("folder_not_found", "few_photos"):
                    raise
                problem = error.code
        region = _text(given, "region")
        gsd = given.get("gsd_m")
        known = isinstance(gsd, int | float) and not isinstance(gsd, bool)
        with self.uow() as store:
            ahead = sum(1 for lot in store.waiting() if lot["state"] in WAITING)
        return {
            "folder": folder,
            "folder_problem": problem,
            "space": self.around.space(Path(folder["path"]), float(gsd), folder["copied"])
            if folder and known and gsd is not None and MIN_GSD <= gsd <= MAX_GSD
            else None,
            "region": self.around.region(region) if region else None,
            "ahead": ahead,
        }

    def _folder(self, credential: Any, address: str | None, entry: str | None) -> Record:
        if address:
            entry = self.around.entry(credential, address)
        path = self.around.folder(credential, entry or "")
        count, size = photos_of(path)
        if count < MIN_PHOTOS:
            raise LotError("few_photos")
        here = same_disk(path, Path(self.around.server().paths["output"]))
        return {"entry": entry, "path": str(path), "photos": count, "bytes": size,
                "copied": 0 if here else size}  # fmt: skip


def _text(given: Mapping[str, Any], name: str) -> str | None:
    value = given.get(name)
    if value is None:
        return None
    limit = MAX_REGION if name == "region" else MAX_ADDRESS * 6
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise LotError("invalid_input", name)
    return value.strip() or None


def address_of(given: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """A folder as a person writes it, or as they chose it in the list."""
    return _text(given, "address"), _text(given, "folder_entry")


def photos_of(folder: Path) -> tuple[int, int]:
    """How many photos the folder has, and their bytes."""
    try:
        with os.scandir(folder) as entries:
            sizes = [e.stat().st_size for e in entries if e.is_file() and PHOTO.fullmatch(e.name)]
    except OSError:
        raise LotError("folder_not_found") from None
    return len(sizes), sum(sizes)


def same_disk(one: Path, other: Path) -> bool:
    """The scripts want the photos in the disk of the output: hard links, relative paths."""
    if one.drive.lower() != other.drive.lower():
        return False
    try:
        return one.stat().st_dev == other.stat().st_dev
    except OSError:
        raise LotError("folder_not_found") from None
