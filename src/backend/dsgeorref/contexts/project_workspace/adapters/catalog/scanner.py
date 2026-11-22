"""Content scanner for hostile external files (REQ-EPIC-041, T09).

The scanner is an external command (for example `clamdscan --fdpass --no-summary`)
called with the path of the staged copy. Exit 0 is clean, exit 1 is a detection
(ClamAV convention); anything else, a timeout or a missing binary means the scan did
not happen, and ingest fails closed. No shell is involved.
"""

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError

DEFAULT_TIMEOUT = 300.0


@dataclass(frozen=True)
class CommandScanner:
    argv: tuple[str, ...]
    timeout: float = DEFAULT_TIMEOUT

    @classmethod
    def parse(cls, command: str | None) -> "CommandScanner | None":
        argv = tuple(shlex.split(command)) if command else ()
        return cls(argv) if argv else None

    def __call__(self, path: Path) -> None:
        try:
            # operator-configured scanner argv, no shell
            done = subprocess.run(  # nosec B603
                [*self.argv, str(path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise CatalogError("scanner_unavailable") from error
        if done.returncode == 1:
            raise CatalogError("content_rejected")
        if done.returncode != 0:
            raise CatalogError("scanner_unavailable")
