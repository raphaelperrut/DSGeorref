"""Recover a publication root after a crash (EPIC-046 Lote 2, SPEC-005 §31 and §175).

`dsgeorref ops artifactset-recover ROOT`:
- a staging no publisher holds any more (its lock is free) was abandoned by a crash: it
  goes, whole, to `.failed` with a FAILED record (`STAGING_FAILED`); one still locked is
  in progress and left alone;
- a published set still writable was renamed and then the publisher died before making
  it read-only: if it passes the independent verifier it is made read-only (reconciled);
  if not, it is reported corrupt and never touched.
Nothing is deleted and no published byte is rewritten.
"""

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ...domain import artifactset as ast
from . import staging as st
from .verifying import Describe, verify_bundle


def _record(root: Path, staging_id: str, when: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0", "publication_record_id": "00000000-0000-4000-8000-000000000000",
        "artifact_set_id": "00000000-0000-4000-8000-000000000000",
        "staging_locator": f"{st.STAGING}/{staging_id}", "final_locator": "",
        "manifest_sha256": ast.ZERO, "started_at": when, "completed_at": when,
    }  # fmt: skip


def _published(root: Path) -> list[Path]:
    found = []
    for path in sorted(root.iterdir()):
        if path.is_dir() and not path.name.startswith(".") and (path / "manifest.json").is_file():
            found.append(path)
    return found


def recover(
    root: Path,
    registry: tuple[Mapping[str, ast.Kind], Mapping[str, ast.Profile]],
    describe: Describe | None,
    clock: Callable[[], str],
) -> dict[str, Any]:
    report: dict[str, list[str]] = {
        "abandoned": [],
        "in_progress": [],
        "reconciled": [],
        "corrupt": [],
    }
    staging = root / st.STAGING
    for folder in sorted(p for p in staging.iterdir() if p.is_dir()) if staging.exists() else []:
        if not st.abandoned(root, folder.name):
            report["in_progress"].append(folder.name)
            continue
        error = ast.ArtifactSetError(
            "STAGING_FAILED", "staging abandonado por uma falha do publicador"
        )
        st.fail(root, folder.name, _record(root, folder.name, clock()), error)
        report["abandoned"].append(folder.name)
    for folder in _published(root):
        if not st.writable(folder):
            continue
        check = verify_bundle(folder, *registry, describe)
        if check["ok"]:
            st.read_only(folder)
            report["reconciled"].append(folder.name)
        else:
            report["corrupt"].append(folder.name)
    return {"ok": not report["corrupt"], **report}
