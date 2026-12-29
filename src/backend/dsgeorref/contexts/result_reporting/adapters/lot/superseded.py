"""The package a new one takes the place of (EPIC-105, ADR-088 D9, REQ-SCM-003): the new one says
which it was, with its SHA-256, and keeps its document and the ones before it."""

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from dsgeorref.contexts.artifact_provenance.adapters.formats import standing
from dsgeorref.contexts.artifact_provenance.domain.formats import READABLE
from dsgeorref.contexts.result_reporting.adapters.lot.packaging import DOCUMENT, Item

KEPT = "historico/entregas"  # the documents of the packages that were in the same place before


def _earlier(path: Path, top: str) -> tuple[bytes | None, dict[str, bytes]]:
    """The document of the package there is, as it was written, and the ones it kept of the
    packages before it, by name."""
    try:
        if path.is_dir():
            kept = {p.relative_to(path).as_posix(): p.read_bytes()
                    for p in sorted((path / KEPT).glob("pacote-*.json"))}  # fmt: skip
            return (path / DOCUMENT).read_bytes(), kept
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.startswith(f"{top}/{KEPT}/")]
            kept = {n.removeprefix(f"{top}/"): archive.read(n) for n in names}
            return archive.read(f"{top}/{DOCUMENT}"), kept
    except (OSError, KeyError, zipfile.BadZipFile):
        return None, {}


def after(target: Path, name: str) -> tuple[dict[str, Any] | None, list[Item]]:
    """What a package says of the one that was in its place, and the documents it keeps: that one
    and the ones before it. A package of a version that does not open here is not replaced."""
    raw, kept = _earlier(target, name)
    if raw is None:
        return None, []
    document = json.loads(raw)
    if standing("lot-package", document) != READABLE:
        raise ValueError(f"{target.name} é de uma versão do sistema que esta não substitui")
    last = max((int(n) for path in kept for n in re.findall(r"-(\d+)\.json$", path)), default=0)
    file = f"{KEPT}/pacote-{last + 1:03d}.json"  # a file that somebody deleted takes no number
    previous = {"created_at": document["created_at"], "sha256": hashlib.sha256(raw).hexdigest(),
                "file": file}  # fmt: skip
    return previous, [Item(n, b) for n, b in {**kept, file: raw}.items()]
