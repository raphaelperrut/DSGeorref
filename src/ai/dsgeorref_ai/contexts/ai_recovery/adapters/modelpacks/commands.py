"""`ops modelpack-verify MANIFEST --dir FOLDER --registry FILE` (EPIC-050 Lote 1): may this
ModelPack run here? Exit 0 usable; 3 refused (a check failed, or the manifest or the
registry does not fit its contract); 1 unusable input (a file that cannot be read).

It hashes the files named by the manifest inside FOLDER and checks them against the
manifest and the registry (domain/verification.py). It reads only: it never downloads,
moves, imports a runtime nor opens a model.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from ...domain import (
    Found,
    RecoveryError,
    parse_manifest,
    parse_registry,
    verification_document,
)

OK, REFUSED, UNUSABLE = 0, 3, 1
CHUNK = 1 << 20


def _hash(path: Path) -> Found | None:
    if not path.is_file():
        return None
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while block := stream.read(CHUNK):
            digest.update(block)
            size += len(block)
    return Found(digest.hexdigest(), size)


def _read(path: Path) -> tuple[Any, str]:
    data = path.read_bytes()
    return json.loads(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


def modelpack_verify_file(
    manifest: Path, folder: Path, registry: Path
) -> tuple[dict[str, Any], int]:
    if not (manifest.is_file() and registry.is_file() and folder.is_dir()):
        return {"ok": False, "problems": ["manifesto, registro ou pasta do pack ausente"]}, UNUSABLE
    try:
        manifest_doc, manifest_sha = _read(manifest)
        registry_doc, registry_sha = _read(registry)
        pack = parse_manifest(manifest_doc)
        known = parse_registry(registry_doc)
        found = {item.name: _hash(folder / item.name) for item in pack.files}
    except RecoveryError as error:
        return {"ok": False, "problems": [str(error)]}, REFUSED
    except (OSError, ValueError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    report = verification_document(known, registry_sha, pack, manifest_sha, found)
    return report, OK if report["ok"] else REFUSED
