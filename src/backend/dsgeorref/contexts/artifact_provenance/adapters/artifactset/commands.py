"""`dsgeorref ops artifactset-publish SOURCE --request FILE --root DIR` and `ops
artifactset-recover ROOT` (EPIC-046 Lote 2), see publishing.py and recovering.py: exit 0
published (recovered without corruption), 3 refused (a HARD validator, the SGV gate, a
conflict, a staging that failed; a corrupt published set), 1 unusable input.

`dsgeorref ops artifactset-verify FOLDER` (EPIC-046 Lote 1): the independent check of an
ArtifactSet bundle. Exit 0 the set is intact; 3 the set is broken (each problem with its
SPEC-005 code: hash, size, path, geospatial metadata, undescribed file, root digest);
1 unusable: no folder, no readable manifest, or a manifest the contract refuses."""

import json
from pathlib import Path
from typing import Any

from ...domain import artifactset as ast
from .loading import load_profiles, load_registry
from .ports import Ports
from .publishing import now, publish
from .recovering import recover
from .verifying import Describe, verify_bundle

OK, BROKEN, UNUSABLE = 0, 3, 1


def artifactset_verify_file(
    folder: Path, describe: Describe | None = None
) -> tuple[dict[str, Any], int]:
    if not (folder / "manifest.json").is_file():
        return {
            "ok": False,
            "problems": [{"code": "MANIFEST_INVALID", "message": "pasta sem manifest.json"}],
        }, UNUSABLE
    try:
        kinds = load_registry()
        report = verify_bundle(folder, kinds, load_profiles(kinds), describe)
    except ast.ArtifactSetError as error:
        return {"ok": False, "problems": [{"code": error.code, "message": error.message}]}, UNUSABLE
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "problems": [{"code": "MANIFEST_INVALID", "message": str(error)}],
        }, UNUSABLE
    return report, OK if report["ok"] else BROKEN


def _problem(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "problems": [{"code": code, "message": message}]}


def artifactset_publish_file(
    source: Path, request: Path, root: Path, ports: Ports
) -> tuple[dict[str, Any], int]:
    try:
        document = json.loads(request.read_text(encoding="utf-8"))
        kinds = load_registry()
        registry = (kinds, load_profiles(kinds))
        if not source.is_dir():
            raise ast.ArtifactSetError("MANIFEST_INVALID", "pasta de origem ausente")
        root.mkdir(parents=True, exist_ok=True)
        ast.parse_request(document, kinds)
    except ast.ArtifactSetError as error:
        return _problem(error.code, error.message), UNUSABLE
    except (OSError, ValueError) as error:
        return _problem("MANIFEST_INVALID", f"entrada inutilizável: {error}"), UNUSABLE
    try:
        return publish(document, source, root, ports, registry), OK
    except ast.ArtifactSetError as error:
        return _problem(error.code, error.message), BROKEN


def artifactset_recover_file(root: Path, ports: Ports) -> tuple[dict[str, Any], int]:
    if not root.is_dir():
        return _problem("STAGING_FAILED", "raiz de publicação ausente"), UNUSABLE
    kinds = load_registry()
    report = recover(root, (kinds, load_profiles(kinds)), ports.describe, now)
    return report, OK if report["ok"] else BROKEN
