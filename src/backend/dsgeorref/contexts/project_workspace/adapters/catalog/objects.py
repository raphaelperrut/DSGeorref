"""Durable content-addressed object store on the local filesystem (STORY-0058).

Write path: stream into tmp/, hash while copying, fsync, then hard-link into
objects/aa/bb/<sha256> (never overwrites) and fsync the directory. A crash leaves
either a tmp file (swept by `recover`) or a complete, verifiable object.
"""

import hashlib
import os
import stat
import tempfile
import time
from pathlib import Path
from typing import BinaryIO

from dsgeorref.contexts.project_workspace.application.catalog.ports import StoredObject
from dsgeorref.contexts.project_workspace.domain.catalog.model import (
    CatalogError,
    object_locator,
)

CHUNK = 1 << 20


class FileObjectStore:
    def __init__(self, base: str) -> None:
        root = Path(base)
        if not root.is_absolute():
            raise CatalogError("authority_unavailable")
        self.base, self.tmp = root, root / "tmp"
        (root / "objects").mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)

    def path(self, digest: str) -> Path:
        return self.base / object_locator(digest)

    def put(self, source: BinaryIO) -> StoredObject:
        descriptor, temporary = tempfile.mkstemp(dir=self.tmp, prefix="ingest-")
        try:
            digest, size = hashlib.sha256(), 0
            with os.fdopen(descriptor, "wb") as target:
                for chunk in iter(lambda: source.read(CHUNK), b""):
                    digest.update(chunk)
                    target.write(chunk)
                    size += len(chunk)
                target.flush()
                os.fsync(target.fileno())
            stored = StoredObject(digest.hexdigest(), size)
            self._publish(Path(temporary), stored)
            return stored
        except OSError as error:
            raise CatalogError("authority_unavailable") from error
        finally:
            Path(temporary).unlink(missing_ok=True)

    def _publish(self, temporary: Path, stored: StoredObject) -> None:
        final = self.path(stored.sha256)
        final.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(temporary, stat.S_IRUSR | stat.S_IRGRP)
        try:
            os.link(temporary, final)
        except FileExistsError:
            if final.stat().st_size != stored.size_bytes:
                raise CatalogError("authority_unavailable") from None
            return
        directory = os.open(final.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def verify(self, digest: str) -> bool:
        target = self.path(digest)
        try:
            with target.open("rb") as handle:
                computed = hashlib.sha256()
                for chunk in iter(lambda: handle.read(CHUNK), b""):
                    computed.update(chunk)
        except OSError:
            return False
        return computed.hexdigest() == digest

    def recover(self, known: set[str], older_than: float) -> dict[str, list[str]]:
        """Sweep stale tmp files; report orphans on disk and catalogued objects missing."""
        removed, cutoff = [], time.time() - older_than
        for leftover in self.tmp.iterdir():
            if leftover.is_file() and leftover.stat().st_mtime < cutoff:
                leftover.unlink(missing_ok=True)
                removed.append(leftover.name)
        on_disk = {item.name for item in (self.base / "objects").glob("*/*/*") if item.is_file()}
        return {
            "removed_tmp": sorted(removed),
            "orphans": sorted(on_disk - known),
            "missing": sorted(digest for digest in known if not self.verify(digest)),
        }
