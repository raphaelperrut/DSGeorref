"""Canonical JSON and the root digest of an ArtifactSet (SPEC-005 §6).

Canonical JSON: keys sorted by code point, no whitespace outside strings, UTF-8 without
escaping non-ASCII, NaN and infinities refused. The root digest is the SHA-256 of the
canonical manifest with its own `root_digest` zeroed (64 zeros) and the descriptors
ordered by `artifact_id`; it covers the manifest, while each artifact keeps its own
SHA-256.
"""

import hashlib
import json
from collections.abc import Mapping
from typing import Any

ZERO = "0" * 64


def canonical(document: Any) -> bytes:
    text = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return text.encode("utf-8")


def root_digest(manifest: Mapping[str, Any]) -> str:
    body = dict(manifest)
    body["root_digest"] = ZERO
    body["artifacts"] = sorted(manifest["artifacts"], key=lambda a: str(a["artifact_id"]))
    return hashlib.sha256(canonical(body)).hexdigest()


def sealed(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """`manifest` with its root digest filled in."""
    return {**manifest, "root_digest": root_digest(manifest)}
