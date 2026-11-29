"""Which supervised stages run on this host, and for which worker (EPIC-067 Lote 2).

One entry per live stage, written once its child leads its group and removed when the
stage ends. A worker killed outright leaves its entries behind; the next worker on the
host reaps the trees whose owner is gone (decision 8). The directory is private: the
worker's user, mode 0700, never a link, and entries are never followed through links.
"""

import contextlib
import json
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .processes import Process, alive, identity

ENTRY_MAX_BYTES = 4096


@dataclass(frozen=True)
class Entry:
    worker: Process
    stage: Process
    job_id: str
    unit_id: str
    attempt_id: str

    @property
    def name(self) -> str:
        return f"{self.stage[0]}-{self.stage[1]}.json"


class Registry:
    def __init__(self, directory: Path) -> None:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("the supervision registry must be a private directory (0700)")
        self.directory = directory
        worker = identity(os.getpid())
        if worker is None:
            raise ValueError("cannot read this worker's own process identity")
        self.worker = worker

    def add(self, stage: Process, job_id: Any, unit_id: Any, attempt_id: Any) -> Entry:
        entry = Entry(self.worker, stage, str(job_id), str(unit_id), str(attempt_id))
        document = json.dumps(
            {
                "worker": list(entry.worker),
                "stage": list(entry.stage),
                "jobId": entry.job_id,
                "unitId": entry.unit_id,
                "attemptId": entry.attempt_id,
            }
        ).encode()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        descriptor = os.open(self.directory / entry.name, flags, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(document)
        return entry

    def remove(self, entry: Entry) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.directory / entry.name)

    def orphans(self) -> Iterator[Entry]:
        """Entries whose worker is gone; an unreadable entry is dropped, never trusted."""
        for path in sorted(self.directory.glob("*.json")):
            entry = _read(path)
            if entry is None:
                path.unlink(missing_ok=True)
            elif not alive(entry.worker):
                yield entry


def _read(path: Path) -> Entry | None:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as handle:
            data = json.loads(handle.read(ENTRY_MAX_BYTES + 1))
        worker, stage = data["worker"], data["stage"]
        entry = Entry(
            (int(worker[0]), int(worker[1])),
            (int(stage[0]), int(stage[1])),
            str(data["jobId"]),
            str(data["unitId"]),
            str(data["attemptId"]),
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None
    return entry if path.name == entry.name else None
