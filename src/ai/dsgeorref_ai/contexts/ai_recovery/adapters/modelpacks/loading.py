"""Building the runner of a ModelPack, only after the pack is verified (EPIC-050 Lote 2,
ADR-052, REQ-AI-015 in part: hash before load).

Every file of the manifest is read once into memory and hashed; the same checks as `ops
modelpack-verify` run on those hashes; only a usable pack becomes a runner, and the
runner's sessions are built from those very bytes. A refused pack raises `PackRefused`
with the full report, so the refusal always says why.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from dsgeorref_geo.contexts.georeferencing.domain.homography import MatcherUse
from numpy.typing import NDArray

from ...domain import (
    Found,
    Matcher,
    ModelPack,
    RunnerSettings,
    parse_manifest,
    parse_registry,
    verification_document,
)
from ..onnx import loftr
from ..onnx.disk_lightglue import EXTRACTOR, MATCHER, DiskLightGlue
from ..onnx.text import DETECT, RECOGNISE, TextReader

Gray = NDArray[np.uint8]
Points = NDArray[np.float64]


class Runner(Protocol):
    """A matcher built from a pack: what georeferencing calls, its budget and its runtime."""

    version: str
    settings: RunnerSettings

    def match(
        self, target: Gray, target_mask: Gray, reference: Gray, reference_mask: Gray
    ) -> tuple[Points, Points, int, int]: ...


Build = Callable[[dict[str, bytes], RunnerSettings, str], Runner]
RUNNERS: dict[str, tuple[tuple[str, ...], Build]] = {
    "disk-lightglue": ((EXTRACTOR, MATCHER), DiskLightGlue),
    "loftr": ((loftr.FEATURES, loftr.COARSE, loftr.FINE), loftr.Loftr),
}


READER = "leitor-de-texto"


class PackRefused(RuntimeError):
    def __init__(self, report: dict[str, Any]):
        failed = [c["check"] for c in report.get("checks", []) if not c["ok"]]
        super().__init__("ModelPack recusado: " + ", ".join(failed or ["sem runner"]))
        self.report = report


@dataclass(frozen=True)
class LoadedMatcher:
    runner: Runner
    use: MatcherUse
    report: dict[str, Any]
    license: str  # SPDX of the pack


def _read(path: Path) -> tuple[Any, str]:
    data = path.read_bytes()
    return json.loads(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Verified:
    """The files of a pack, read and hashed once, and what the registry says of them."""

    pack: ModelPack
    matcher: Matcher | None
    models: dict[str, bytes]
    report: dict[str, Any]

    def needs(self, names: tuple[str, ...]) -> Matcher:
        """The registered entry of a usable pack that has these files, or PackRefused."""
        if not self.report["ok"] or self.matcher is None:
            raise PackRefused(self.report)
        if any(name not in self.models for name in names):
            raise PackRefused(self.report)
        return self.matcher


def verified(manifest: Path, folder: Path, registry: Path) -> Verified:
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
    return Verified(pack, known.matcher(pack.matcher_id), models, report)


def load_matcher(
    manifest: Path, folder: Path, registry: Path, settings: RunnerSettings
) -> LoadedMatcher:
    """The runner of a usable pack; raises PackRefused, RecoveryError (a document off its
    contract), RuntimeUnavailable (no ONNX Runtime) or OSError (unreadable files)."""
    checked = verified(manifest, folder, registry)
    pack, known_runner = checked.pack, RUNNERS.get(checked.pack.matcher_id)
    if known_runner is None:
        raise PackRefused(checked.report)
    needed, build = known_runner
    matcher = checked.needs(needed)
    runner = build(checked.models, settings, pack.runtime_min_version)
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
    return LoadedMatcher(runner, use, checked.report, pack.license_spdx)


def load_reader(
    manifest: Path, folder: Path, registry: Path, threads: int
) -> tuple[TextReader, dict[str, str]]:
    """The text reader of a usable pack, and what it is, for the document it writes."""
    checked = verified(manifest, folder, registry)
    checked.needs((DETECT, RECOGNISE))
    if checked.pack.matcher_id != READER:
        raise PackRefused(checked.report)
    pack = checked.pack
    reader = TextReader(checked.models, threads, pack.runtime_min_version)
    told = {"pack_id": pack.pack_id, "pack_version": pack.version, "pack_sha256": pack.sha256,
            "runtime": pack.runtime, "runtime_version": reader.version}  # fmt: skip
    return reader, told
