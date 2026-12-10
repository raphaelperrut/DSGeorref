"""The ModelPack manifest (EPIC-050 Lote 1, ADR-052, REQ-AI-001, REQ-AIE-008): the weights
of one AI matcher, described file by file, pinned by SHA-256 and licensed.

The manifest only describes the pack. Whether the pack may run is decided against the
matcher registry (registry.py) and the files actually found (verification.py).

Invariants:
- every file has a plain name (no folder, so it never points outside the pack's folder),
  its SHA-256, its size and the https address it came from; names never repeat;
- `sha256` is the digest of the pack: SHA-256 of the canonical JSON of the files (name,
  sha256 and bytes, sorted by name); a manifest whose digest does not match its own files
  is refused;
- `signature` is null until signed ModelPacks arrive (EPIC-080): integrity comes from the
  hash pinned in the registry; nothing is ever downloaded at run time.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .fields import (
    HEX64,
    IDENT,
    SEMVER,
    RecoveryError,
    choice,
    entries,
    exact,
    field,
    text,
    unique,
)

MANIFEST_SCHEMA_VERSION = "2.0.0"
DETERMINISM = ("DETERMINISTIC", "SEEDED", "BOUNDED_NONDETERMINISTIC")
RUNTIMES = ("onnxruntime",)
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
HTTPS = re.compile(r"^https://[^\s]+$")
SPDX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]{0,63}$")
MANIFEST_KEYS = (
    "schema_version",
    "id",
    "version",
    "matcher_id",
    "capabilities",
    "runtime",
    "license",
    "files",
    "sha256",
    "determinism_level",
    "signature",
)


@dataclass(frozen=True)
class PackFile:
    name: str
    sha256: str
    bytes: int
    url: str


@dataclass(frozen=True)
class ModelPack:
    pack_id: str
    version: str
    matcher_id: str
    capabilities: tuple[str, ...]
    runtime: str
    runtime_min_version: str
    license_spdx: str
    license_source: str
    files: tuple[PackFile, ...]
    sha256: str
    determinism_level: str


def pack_digest(files: tuple[PackFile, ...]) -> str:
    """SHA-256 of the canonical JSON of the files: the same files give the same digest."""
    rows = [{"bytes": f.bytes, "name": f.name, "sha256": f.sha256} for f in files]
    rows.sort(key=lambda row: str(row["name"]))
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def _file(record: Any, where: str) -> PackFile:
    row = exact(record, ("name", "sha256", "bytes", "url"), where)
    size = field(row, "bytes", int, where)
    if size < 1:
        raise RecoveryError(f"{where}: bytes deve ser >= 1")
    return PackFile(
        name=text(row, "name", where, FILE_NAME),
        sha256=text(row, "sha256", where, HEX64),
        bytes=size,
        url=text(row, "url", where, HTTPS),
    )


def _files(record: Mapping[str, Any], where: str) -> tuple[PackFile, ...]:
    rows = entries(record, "files", where)
    if not rows:
        raise RecoveryError(f"{where}: ao menos um arquivo")
    files = tuple(_file(row, f"{where}: files[{i}]") for i, row in enumerate(rows))
    unique([f.name for f in files], "arquivo", where)
    return files


def _capabilities(record: Mapping[str, Any], where: str) -> tuple[str, ...]:
    values = entries(record, "capabilities", where)
    if not values or any(not isinstance(v, str) or not IDENT.match(v) for v in values):
        raise RecoveryError(f"{where}: capabilities lista ids de capability")
    unique(values, "capability", where)
    return tuple(values)


def parse_manifest(document: Any) -> ModelPack:
    where = "manifesto do ModelPack"
    record = exact(document, MANIFEST_KEYS, where)
    if record["schema_version"] != MANIFEST_SCHEMA_VERSION:
        raise RecoveryError(f"{where}: schema_version deve ser {MANIFEST_SCHEMA_VERSION}")
    if record["signature"] is not None:
        raise RecoveryError(f"{where}: signature é null até os ModelPacks assinados (EPIC-080)")
    runtime = exact(record["runtime"], ("engine", "min_version"), f"{where}: runtime")
    license_ = exact(record["license"], ("spdx", "source"), f"{where}: license")
    files = _files(record, where)
    digest = text(record, "sha256", where, HEX64)
    if digest != pack_digest(files):
        raise RecoveryError(f"{where}: sha256 não confere com os arquivos do próprio manifesto")
    return ModelPack(
        pack_id=text(record, "id", where, IDENT),
        version=text(record, "version", where, SEMVER),
        matcher_id=text(record, "matcher_id", where, IDENT),
        capabilities=_capabilities(record, where),
        runtime=choice(runtime, "engine", f"{where}: runtime", RUNTIMES),
        runtime_min_version=text(runtime, "min_version", f"{where}: runtime", SEMVER),
        license_spdx=text(license_, "spdx", f"{where}: license", SPDX),
        license_source=text(license_, "source", f"{where}: license", HTTPS),
        files=files,
        sha256=digest,
        determinism_level=choice(record, "determinism_level", where, DETERMINISM),
    )
