"""The scenes the system downloaded, kept for the next lots (EPIC-061 Lote 1, ADR-093,
REQ-CAC-001).

One folder on the disk of the lots: `arquivos/SHA256/NAME` the files by their content,
`registros/` what each address gave, `usos/SHA256/` the lots that have it. In the folder of a
lot the file is another name of the same one (a hard link), so it takes no space twice.

`take` gives a lot what is kept of an address, only after its SHA-256 is read again: a file
that changed leaves the store and is downloaded as if it had never been there. `keep` puts a
file that is in a lot into the store. Neither ever fails a lot: what goes wrong is said on
stderr, and the scene is downloaded, or only stays in the lot, as before the store.
"""

import json
import os
import shutil
import sys
import uuid
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...domain.scenes.errors import SceneError
from ...domain.scenes.stored import (
    Stored,
    address_key,
    may_keep,
    parse_stored,
    stored_document,
    use_document,
    use_key,
)
from ..sources.indexing import file_sha256

FILES, RECORDS, USES = "arquivos", "registros", "usos"
STORE_ENV, LOT_ENV = "DSGEOREF_SCENE_STORE", "DSGEOREF_SCENE_LOT"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _write(path: Path, document: Any) -> None:
    """Whole or not at all: another lot may be reading it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    made = path.with_name(f".{uuid.uuid4().hex}.json")
    made.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(made, path)


def _same(one: Path, other: Path) -> bool:
    return one.exists() and other.exists() and one.samefile(other)


def _name_too(source: Path, target: Path, *, copies: bool) -> None:
    """`target` becomes another name of `source`, in place of what is there; a copy where the
    disk does not do that, if `copies`."""
    if _same(source, target):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    made = target.with_name(f".{uuid.uuid4().hex}.parte")
    try:
        try:
            os.link(source, made)
        except OSError:
            if not copies:
                raise
            shutil.copyfile(source, made)
        os.replace(made, target)
    finally:
        made.unlink(missing_ok=True)


class SceneStore:
    def __init__(self, folder: Path, lot: str | None = None) -> None:
        self.folder, self.lot = folder, lot

    def path(self, stored: Stored) -> Path:
        return self.folder / FILES / stored.sha256 / stored.file

    def _record(self, url: str) -> Path:
        return self.folder / RECORDS / f"{address_key(url)}.json"

    def find(self, url: str) -> Stored | None:
        try:
            document = json.loads(self._record(url).read_text(encoding="utf-8"))
            return parse_stored(document, url)
        except (OSError, ValueError):
            return None

    def _sound(self, stored: Stored) -> bool:
        """The file is there and is what was kept; one that is not, leaves."""
        path = self.path(stored)
        if not path.is_file():
            return False
        if file_sha256(path) == (stored.sha256, stored.size):
            return True
        _say(f"{stored.file}: a cena guardada mudou ou se estragou; será baixada de novo")
        with suppress(OSError):  # still open somewhere: the new one takes its place
            path.unlink()
        return False

    def take(self, url: str, target: Path, size: int | None) -> Stored | None:
        """Puts at `target` what is kept of `url`; None when it has to be downloaded. `size`:
        what the catalogue says now, when it does: another one is another file."""
        stored = self.find(url)
        if stored is None or size not in (None, stored.size):
            return None
        try:
            if not self._sound(stored):
                return None
            _name_too(self.path(stored), target, copies=True)
            self._used(stored.sha256, target)
        except OSError as error:
            _say(f"{stored.file}: a cena guardada não pôde ser usada ({error}); será baixada")
            return None
        _say(f"{stored.file}: já estava guardada ({stored.size / 1e6:.0f} MB); não foi baixada")
        return stored

    def keep(self, path: Path, scene: Mapping[str, str], rights: Mapping[str, Any],
             content: tuple[str, int], origin: str = "downloaded") -> bool:  # fmt: skip
        """`path`, in the folder of a lot, kept for the next ones: as another name of the same
        file, or, when that content is here already, the lot gets the name of the one kept."""
        if not may_keep(rights):
            return False
        try:
            document = stored_document(scene, rights, content, origin, _now())
            stored = parse_stored(document, scene["url"])
            mine = self.path(stored)
            if not _same(mine, path):
                if self._sound(stored):
                    _name_too(mine, path, copies=False)
                else:
                    _name_too(path, mine, copies=False)
            _write(self._record(stored.url), document)
            self._used(stored.sha256, path)
        except (OSError, SceneError) as error:
            _say(f"{path.name}: não ficou guardada para os próximos lotes ({error})")
            return False
        return True

    def _used(self, sha256: str, path: Path) -> None:
        file = str(path.absolute())
        name = f"{use_key(self.lot, file)}.json"
        _write(self.folder / USES / sha256 / name, use_document(sha256, self.lot, file, _now()))


def store_of(env: Mapping[str, str]) -> SceneStore | None:
    """The store the one who runs the lot says; without it, each lot keeps its own scenes."""
    folder = env.get(STORE_ENV)
    return SceneStore(Path(folder), env.get(LOT_ENV) or None) if folder else None
