"""The filesystem steps of a publication (EPIC-046 Lote 2, SPEC-005 §31, ADR-023).

Staging lives in `ROOT/.staging/<staging id>/`, on the same filesystem as the published
sets, so the final rename is atomic; a lock file next to it, held (flock) for as long as
the publisher lives, tells an abandoned staging from one in progress. A staging that
failed goes, whole, to `ROOT/.failed/<staging id>/` with a FAILED publication record:
nothing partial is ever PUBLISHED, and nothing is deleted.
"""

import fcntl
import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

from ...domain import artifactset as ast

STAGING, FAILED, RECORD = ".staging", ".failed", "publication-record.json"
READ_ONLY_FILE, READ_ONLY_DIR = 0o444, 0o555


def fsync_file(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def fsync_tree(folder: Path) -> int:
    """fsync every directory under `folder`, deepest first, then `folder`; how many."""
    folders = sorted((p for p in folder.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts))
    for path in [*folders, folder]:
        fsync_file(path)
    return len(folders) + 1


def copy_in(source: Path, target: Path) -> tuple[int, str]:
    """Copy `source` to `target` (new), fsync it, and give its size and SHA-256."""
    import hashlib

    digest, size = hashlib.sha256(), 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reading, target.open("xb") as writing:
        while chunk := reading.read(1 << 20):
            digest.update(chunk)
            size += len(chunk)
            writing.write(chunk)
        writing.flush()
        os.fsync(writing.fileno())
    return size, digest.hexdigest()


def write_json(path: Path, document: Any) -> None:
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


@contextmanager
def locked(root: Path, staging_id: str) -> Iterator[Path]:
    """The staging folder of `staging_id`, created and locked while the block runs."""
    (root / STAGING).mkdir(parents=True, exist_ok=True)
    lock: IO[str] = (root / STAGING / f"{staging_id}.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = root / STAGING / staging_id
        folder.mkdir()
        yield folder
    finally:
        lock.close()


def abandoned(root: Path, staging_id: str) -> bool:
    """Whether no publisher holds the lock of `staging_id` any more."""
    path = root / STAGING / f"{staging_id}.lock"
    if not path.exists():
        return True
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True


def fail(root: Path, staging_id: str, record: dict[str, Any], error: ast.ArtifactSetError) -> Path:
    """Move the staging of `staging_id`, whole, to `.failed` with a FAILED record."""
    target = root / FAILED / staging_id
    target.parent.mkdir(parents=True, exist_ok=True)
    source = root / STAGING / staging_id
    if source.exists():
        shutil.move(source, target)
    else:
        target.mkdir()
    (target / RECORD).unlink(missing_ok=True)
    write_json(
        target / RECORD,
        {
            **record,
            "status": "FAILED",
            "final_locator": "",
            "fsync_evidence": {"error": {"code": error.code, "message": error.message}},
        },
    )
    (root / STAGING / f"{staging_id}.lock").unlink(missing_ok=True)
    fsync_file(target.parent)
    return target


def read_only(folder: Path) -> None:
    for path in sorted(folder.rglob("*"), key=lambda p: -len(p.parts)):
        path.chmod(READ_ONLY_DIR if path.is_dir() else READ_ONLY_FILE)
    folder.chmod(READ_ONLY_DIR)


def writable(folder: Path) -> bool:
    return any(p.stat().st_mode & 0o222 for p in [folder, *folder.rglob("*")])
