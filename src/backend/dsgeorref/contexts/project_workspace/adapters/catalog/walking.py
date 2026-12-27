"""The same guarded resolution where a folder cannot be opened relative to another (EPIC-033).

Windows has no `openat` nor `O_NOFOLLOW`. Each step of the path is looked at without following
it, and a link, a junction or any other reparse point is refused; so is a name Windows would
read as something else (a stream, a device, a trailing dot). Between looking and opening, who
already writes in the folder could swap it: that person can also change the photos themselves.
"""

import os
import re
import stat
from pathlib import Path, PurePosixPath

from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError

REPARSE, HIDDEN, SYSTEM = 0x400, 0x2, 0x4
DEVICE = re.compile(r"(?i)(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?")


def safe_name(name: str) -> bool:
    return not (set(name) & set(':*?"<>|') or name[-1:] in (".", " ") or DEVICE.fullmatch(name))


def _attributes(info: os.stat_result) -> int:
    return int(getattr(info, "st_file_attributes", 0))


def leads_away(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(_attributes(info) & REPARSE)


def kept_from_view(info: os.stat_result) -> bool:
    """The recycle bin, `System Volume Information` and what the person hid."""
    return bool(_attributes(info) & (HIDDEN | SYSTEM))


def walked(root: str, relative: PurePosixPath) -> tuple[Path, os.stat_result]:
    """The path of the entry, with every step of it looked at."""
    here = Path(root)
    try:
        info = here.lstat()
    except OSError as error:
        raise CatalogError("root_not_found") from error
    if not stat.S_ISDIR(info.st_mode):
        raise CatalogError("root_not_found")
    for part in relative.parts:
        if not safe_name(part) or not stat.S_ISDIR(info.st_mode):
            raise CatalogError("entry_not_found")
        here = here / part
        try:
            info = here.lstat()
        except OSError as error:
            raise CatalogError("entry_not_found") from error
        if leads_away(info):
            raise CatalogError("entry_not_found")
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise CatalogError("entry_not_found")
    return here, info


def listed(folder: Path) -> list[tuple[str, os.stat_result]]:
    found = []
    try:
        names = sorted(os.listdir(folder))
    except OSError as error:  # a folder of someone else's account
        raise CatalogError("entry_not_found") from error
    for name in names:
        try:
            info = (folder / name).lstat()
        except OSError:
            continue
        if safe_name(name) and not leads_away(info) and not kept_from_view(info):
            found.append((name, info))
    return found
