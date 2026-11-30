"""Checkpoint compatibility manifests (EPIC-066 Lote 1, ADR-038, REQ-BEX-006).

A handler no longer chooses an opaque compatibility digest. It declares what its checkpoint
depends on, and the server derives the digest from that declaration:

- `format`: the version of the checkpoint's own layout, as the handler writes it;
- `codeVersion`: the version of the code that wrote it (handler or algorithm);
- `inputs`: name -> SHA-256 of every input the checkpoint was computed from;
- `schemas`: name -> version of every schema the checkpoint relies on.

The canonical text is the manifest as JSON with sorted keys, no spaces and ASCII only; the
compatibility digest is the SHA-256 of that text. Two manifests are compatible exactly when
their canonical texts are equal, so the same declaration always gives the same digest.

Every restore leaves one decision (Lote 2, jobs_v14): `reused`, `none` (no checkpoint with
a manifest for this unit and spec), `incompatible` (the latest one declares something else;
`mismatch` names what), `digest_mismatch` (the content changed or cannot be read) or
`unverified` (no verifier can confirm the content, so nothing is reused) or `released`
(Lote 3: the checkpoint it would reuse was released).

A checkpoint is released once (Lote 3, jobs_v15), for one of RELEASE_REASONS: `superseded`
(its unit saved a newer one), `unit_closed` (its unit succeeded or was cancelled),
`retention` (its job stayed terminal past the batch profile's retention) or
`legacy_without_manifest` (written before jobs_v13). Released means never reused here; the
content belongs to BC-013, which the CheckpointReleased job event tells.
"""

import hashlib
import json
import re
from typing import Any

from .model import JobError, check_digest

# Every restore outcome, as the database stores it (jobs_v14) and the API shows it.
DECISIONS = ("reused", "none", "incompatible", "digest_mismatch", "unverified", "released")
RELEASE_REASONS = ("superseded", "unit_closed", "retention", "legacy_without_manifest")
FIELDS = frozenset({"format", "codeVersion", "inputs", "schemas"})
MAX_ENTRIES = 64
_NAME = re.compile(r"[a-z0-9][a-z0-9._/-]{0,127}")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


def check_manifest(value: Any) -> dict[str, Any]:
    """The manifest as declared, or JobError invalid_input (checkpoint-manifest.schema.json)."""
    if not isinstance(value, dict) or set(value) != FIELDS:
        raise JobError("invalid_input")
    _text(value["format"], _NAME)
    _text(value["codeVersion"], _VERSION)
    inputs = _entries(value["inputs"])
    for digest in inputs.values():
        check_digest(digest)
    for version in _entries(value["schemas"]).values():
        _text(version, _VERSION)
    return {
        "format": value["format"],
        "codeVersion": value["codeVersion"],
        "inputs": dict(inputs),
        "schemas": dict(value["schemas"]),
    }


def canonical(manifest: dict[str, Any]) -> str:
    """The canonical text of a checked manifest: sorted keys, no spaces, ASCII."""
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compat_digest(text: str) -> str:
    """The compatibility digest of a canonical text (jobs.checkpoints CHECK, jobs_v13)."""
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def mismatch(declared: dict[str, Any], stored: dict[str, Any]) -> list[str]:
    """What two checked manifests declare differently: `format`, `codeVersion`,
    `inputs.<name>` and `schemas.<name>` (a name on one side only counts), sorted."""
    fields = [field for field in ("format", "codeVersion") if declared[field] != stored[field]]
    for group in ("inputs", "schemas"):
        names = set(declared[group]) | set(stored[group])
        fields += [
            f"{group}.{name}"
            for name in names
            if declared[group].get(name) != stored[group].get(name)
        ]
    return sorted(fields)


def _entries(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or len(value) > MAX_ENTRIES:
        raise JobError("invalid_input")
    for name in value:
        _text(name, _NAME)
    return value


def _text(value: Any, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise JobError("invalid_input")
    return value
