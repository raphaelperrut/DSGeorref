"""Verify an ArtifactSet bundle independently of whoever wrote it (SPEC-005, EPIC-046).

A bundle is a folder with `manifest.json` at its root (and, once published, its
`publication-record.json`) and every artifact at its relative path. Nothing is trusted:
- the manifest is read against the contract, the registry and the known profiles, and
  its root digest is recomputed;
- every path must resolve inside the folder without passing through a symlink, to a
  regular file of the declared size and SHA-256;
- no file may be in the folder without being described;
- a geospatial artifact is opened by an independent reader (`describe`, given by the
  caller) and what the file says must be what the descriptor declares.
Each problem keeps its SPEC-005 code; the first problem never hides the others.
"""

import hashlib
import json
import stat
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ...domain import artifactset as ast

Describe = Callable[[Path], Mapping[str, Any]]  # what a raster file says of itself
BUNDLE = ("manifest.json", "publication-record.json")
CHUNK = 1 << 20


def _problem(code: str, message: str, artifact: str | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, **({"artifact_id": artifact} if artifact else {})}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def resolve(folder: Path, relative: str) -> Path:
    """The file `relative` names inside `folder`, never through a symlink nor outside."""
    current = folder
    for segment in ast.safe_relative(relative):
        current = current / segment
        if current.is_symlink():
            raise ast.ArtifactSetError("PATH_UNSAFE", f"{relative}: passa por link simbólico")
    if not current.resolve().is_relative_to(folder.resolve()):
        raise ast.ArtifactSetError("PATH_UNSAFE", f"{relative}: fora do set")
    return current


def _file(folder: Path, item: ast.Descriptor, describe: Describe | None) -> list[dict[str, Any]]:
    path = resolve(folder, item.relative_path)
    info = path.lstat() if path.exists() or path.is_symlink() else None
    if info is None or not stat.S_ISREG(info.st_mode):
        return [
            _problem(
                "HASH_MISMATCH", f"{item.relative_path}: ausente ou não é arquivo", item.artifact_id
            )
        ]
    if info.st_size != item.size_bytes:
        return [
            _problem(
                "SIZE_MISMATCH",
                f"{item.relative_path}: {info.st_size} bytes, declarado {item.size_bytes}",
                item.artifact_id,
            )
        ]
    if file_sha256(path) != item.sha256:
        return [
            _problem(
                "HASH_MISMATCH",
                f"{item.relative_path}: SHA-256 diferente do declarado",
                item.artifact_id,
            )
        ]
    if item.geospatial is None:
        return []
    if describe is None:
        return [
            _problem(
                "VALIDATION_HARD_FAIL",
                f"{item.relative_path}: sem leitor geoespacial nesta instância",
                item.artifact_id,
            )
        ]
    wrong = ast.mismatches(item.geospatial, describe(path))
    if wrong:
        return [
            _problem(
                "GEOSPATIAL_METADATA_MISMATCH",
                f"{item.relative_path}: {', '.join(wrong)} diferente(s) do arquivo",
                item.artifact_id,
            )
        ]
    return []


def _undescribed(folder: Path, described: set[str]) -> list[dict[str, Any]]:
    found = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder).as_posix()
        if path.is_dir() and not path.is_symlink():
            continue
        if relative not in described and relative not in BUNDLE:
            found.append(_problem("MANIFEST_INVALID", f"{relative}: arquivo no set sem descritor"))
    return found


def verify_bundle(
    folder: Path,
    kinds: Mapping[str, ast.Kind],
    profiles: Mapping[str, ast.Profile],
    describe: Describe | None = None,
) -> dict[str, Any]:
    """The verification report of the bundle in `folder` (raises only if it is unreadable)."""
    document = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest = ast.parse_manifest(document, kinds, set(profiles))
    problems = []
    if ast.root_digest(document) != manifest.root_digest:
        problems.append(_problem("MANIFEST_INVALID", "root_digest não confere com o manifesto"))
    for item in manifest.artifacts:
        try:
            problems += _file(folder, item, describe)
        except ast.ArtifactSetError as error:
            problems.append(_problem(error.code, error.message, item.artifact_id))
        except OSError as error:
            problems.append(
                _problem("VALIDATION_HARD_FAIL", f"{item.relative_path}: {error}", item.artifact_id)
            )
    problems += _undescribed(folder, {a.relative_path for a in manifest.artifacts})
    return {
        "ok": not problems,
        "artifact_set_id": manifest.artifact_set_id,
        "artifact_set_version": manifest.artifact_set_version,
        "root_digest": manifest.root_digest,
        "manifest_sha256": file_sha256(folder / "manifest.json"),
        "artifacts": len(manifest.artifacts),
        "problems": problems,
    }
