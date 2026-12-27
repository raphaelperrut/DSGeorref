"""Resolve opaque workspace entries inside a registered root (REQ-FS-001).

Every component is opened relative to its parent directory with O_NOFOLLOW, so a
symlink anywhere in the path is refused, and the final descriptor is re-checked
against the root device and inode chain. Nothing here trusts a caller path.
"""

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import BinaryIO
from uuid import UUID

from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    CatalogError,
    decode_entry,
    encode_entry,
)

from . import walking

# Windows has none of these flags nor opening relative to a directory: there each step is looked
# at instead (walking.py, EPIC-033).
RELATIVE = os.open in os.supports_dir_fd
_SAFE = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
DIRECTORY = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _SAFE
FILE = os.O_RDONLY | _SAFE | getattr(os, "O_NONBLOCK", 0)


@dataclass(frozen=True)
class Entry:
    entry_id: str
    parent_id: str | None
    name: str
    kind: str
    size_bytes: int | None


@contextmanager
def opened(root: str, relative: PurePosixPath) -> Iterator[tuple[int, os.stat_result]]:
    """Open the entry without following symlinks; yields (fd, stat)."""
    if not RELATIVE or not os.path.isabs(root):  # without it, who calls uses walking.py
        raise CatalogError("authority_unavailable")
    descriptors: list[int] = []
    try:
        try:
            current = os.open(root, DIRECTORY)
        except OSError as error:
            raise CatalogError("root_not_found") from error
        descriptors.append(current)
        parts = relative.parts
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            try:
                current = os.open(part, FILE if last else DIRECTORY, dir_fd=current)
            except OSError as error:
                # ELOOP/ENOTDIR from O_NOFOLLOW: a symlink or escape attempt.
                raise CatalogError("entry_not_found") from error
            descriptors.append(current)
        info = os.fstat(current)
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise CatalogError("entry_not_found")
        yield current, info
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def root_of(entry_id: str) -> UUID:
    return decode_entry(entry_id)[0]


def entry(root_id: UUID, root: str, entry_id: str) -> Entry:
    relative = _relative(root_id, entry_id)
    if not RELATIVE:
        return _describe(root_id, relative, walking.walked(root, relative)[1])
    with opened(root, relative) as (_fd, info):
        return _describe(root_id, relative, info)


def children(root_id: UUID, root: str, entry_id: str | None) -> list[Entry]:
    """List one directory level; symlinks and special files are not listed."""
    relative = _relative(root_id, entry_id) if entry_id else PurePosixPath("")
    if not RELATIVE:
        folder, info = walking.walked(root, relative)
        if not stat.S_ISDIR(info.st_mode):
            raise CatalogError("invalid_entry")
        return [_describe(root_id, relative / name, i) for name, i in walking.listed(folder)]
    with opened(root, relative) as (descriptor, info):
        if not stat.S_ISDIR(info.st_mode):
            raise CatalogError("invalid_entry")
        found = []
        for name in sorted(os.listdir(descriptor)):
            child = relative / name if relative.parts else PurePosixPath(name)
            try:
                described = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(described.st_mode) or stat.S_ISREG(described.st_mode):
                found.append(_describe(root_id, child, described))
        return found


def _relative(root_id: UUID, entry_id: str) -> PurePosixPath:
    root, relative = decode_entry(entry_id)
    if root != root_id:
        raise CatalogError("entry_not_found")
    return relative


def _describe(root_id: UUID, relative: PurePosixPath, info: os.stat_result) -> Entry:
    text = relative.as_posix() if relative.parts else ""
    parent = relative.parent.as_posix() if len(relative.parts) > 1 else ""
    directory = stat.S_ISDIR(info.st_mode)
    return Entry(
        encode_entry(root_id, text),
        None if not relative.parts else encode_entry(root_id, parent),
        relative.name or "/",
        "directory" if directory else "file",
        None if directory else info.st_size,
    )


@contextmanager
def source(root_id: UUID, root: str, entry_id: str) -> Iterator[BinaryIO]:
    """Read a regular file through the same no-follow resolution as browsing."""
    relative = _relative(root_id, entry_id)
    if not RELATIVE:
        path, info = walking.walked(root, relative)
        if not stat.S_ISREG(info.st_mode):
            raise CatalogError("invalid_entry")
        with path.open("rb") as handle:
            now = os.fstat(handle.fileno())
            if (now.st_dev, now.st_ino) != (info.st_dev, info.st_ino):
                raise CatalogError("entry_not_found")  # swapped after it was looked at
            yield handle
        return
    with opened(root, relative) as (descriptor, info):
        if not stat.S_ISREG(info.st_mode):
            raise CatalogError("invalid_entry")
        with os.fdopen(os.dup(descriptor), "rb") as handle:
            yield handle
