"""`dsgeorref ops artifactset-verify FOLDER` (EPIC-046 Lote 1): the independent check of an
ArtifactSet bundle. Exit 0 the set is intact; 3 the set is broken (each problem with its
SPEC-005 code: hash, size, path, geospatial metadata, undescribed file, root digest);
1 unusable: no folder, no readable manifest, or a manifest the contract refuses."""

from pathlib import Path
from typing import Any

from ...domain import artifactset as ast
from .loading import load_profiles, load_registry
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
