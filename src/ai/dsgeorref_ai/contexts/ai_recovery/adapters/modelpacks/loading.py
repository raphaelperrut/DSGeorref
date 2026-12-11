"""Building the runner of a ModelPack, only after the pack is verified (EPIC-050 Lote 2,
ADR-052, REQ-AI-015 in part: hash before load).

Every file of the manifest is read once into memory and hashed; the same checks as `ops
modelpack-verify` run on those hashes; only a usable pack becomes a runner, and the
runner's sessions are built from those very bytes. A refused pack raises `PackRefused`
with the full report, so the refusal always says why.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.georeferencing.domain.homography import MatcherUse

from ...domain import (
    Found,
    RunnerSettings,
    parse_manifest,
    parse_registry,
    verification_document,
)
from ..onnx.disk_lightglue import EXTRACTOR, MATCHER, DiskLightGlue

RUNNERS = {"disk-lightglue": (EXTRACTOR, MATCHER)}


class PackRefused(RuntimeError):
    def __init__(self, report: dict[str, Any]):
        failed = [c["check"] for c in report.get("checks", []) if not c["ok"]]
        super().__init__("ModelPack recusado: " + ", ".join(failed or ["sem runner"]))
        self.report = report


@dataclass(frozen=True)
class LoadedMatcher:
    runner: DiskLightGlue
    use: MatcherUse
    report: dict[str, Any]
    license: str  # SPDX of the pack


def _read(path: Path) -> tuple[Any, str]:
    data = path.read_bytes()
    return json.loads(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


def load_matcher(
    manifest: Path, folder: Path, registry: Path, settings: RunnerSettings
) -> LoadedMatcher:
    """The runner of a usable pack; raises PackRefused, RecoveryError (a document off its
    contract), RuntimeUnavailable (no ONNX Runtime) or OSError (unreadable files)."""
    manifest_doc, manifest_sha = _read(manifest)
    registry_doc, registry_sha = _read(registry)
    pack, known = parse_manifest(manifest_doc), parse_registry(registry_doc)
    models: dict[str, bytes] = {}
    found: dict[str, Found | None] = {}
    for item in pack.files:
        path = folder / item.name
        data = path.read_bytes() if path.is_file() else None
        found[item.name] = (
            None if data is None else Found(hashlib.sha256(data).hexdigest(), len(data))
        )
        if data is not None:
            models[item.name] = data
    report = verification_document(known, registry_sha, pack, manifest_sha, found)
    needed = RUNNERS.get(pack.matcher_id, ())
    if not report["ok"] or not needed or any(name not in models for name in needed):
        raise PackRefused(report)
    matcher = known.matcher(pack.matcher_id)
    if matcher is None:  # verified above; keeps the type checker honest
        raise PackRefused(report)
    runner = DiskLightGlue(models, settings, pack.runtime_min_version)
    use = MatcherUse(
        matcher_id=matcher.matcher_id,
        matcher_version=matcher.matcher_version,
        capability=matcher.capability,
        pack_id=pack.pack_id,
        pack_version=pack.version,
        pack_sha256=pack.sha256,
        runtime=pack.runtime,
        runtime_version=runner.version,
        determinism_level=pack.determinism_level,
    )
    return LoadedMatcher(runner, use, report, pack.license_spdx)
