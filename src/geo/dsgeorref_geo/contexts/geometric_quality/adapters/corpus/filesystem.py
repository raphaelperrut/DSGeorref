"""The corpus files on a local disk (EPIC-021 Lote 2), confined to the corpus root.

Paths in a manifest are relative to the root named by `storage.root_env`; any path that
resolves outside the root is refused, so a manifest can never make the verifier read
elsewhere. Hashes are computed in chunks: references reach gigabytes.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

CHUNK = 1 << 20


class OutsideRoot(ValueError):
    """The manifest points outside the corpus root."""


class LocalCorpusFiles:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if path != self.root and self.root not in path.parents:
            raise OutsideRoot(relative)
        return path

    def locate(self, relative: str) -> Path:
        """The absolute path of a manifest path, refused outside the root."""
        return self._path(relative)

    def size(self, relative: str) -> int | None:
        path = self._path(relative)
        return path.stat().st_size if path.is_file() else None

    def sha256(self, relative: str) -> str:
        digest = hashlib.sha256()
        with self._path(relative).open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def read_json(self, relative: str) -> Any:
        return json.loads(self._path(relative).read_text(encoding="utf-8"))
