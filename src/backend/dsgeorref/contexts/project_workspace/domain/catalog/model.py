"""BC-003 catalog model: opaque entry identifiers, content identity and state machines.

Pure domain: no I/O. Filesystem resolution and persistence live in adapters.
"""

import base64
import binascii
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import ClassVar
from uuid import UUID


class CatalogError(Exception):
    """Typed domain failure; transports map `code` to Problem Details (REQ-RUN-006)."""

    PUBLIC: ClassVar[dict[str, str]] = {
        "invalid_entry": "validation_failed",
        "invalid_input": "validation_failed",
        "root_not_found": "not_found",
        "entry_not_found": "not_found",
        "project_not_found": "not_found",
        "asset_not_found": "not_found",
        "transition_not_allowed": "precondition_failed",
        "immutable": "conflict",
        "duplicate": "conflict",
        "hash_mismatch": "conflict",
        "asset_too_large": "validation_failed",
        "content_rejected": "validation_failed",
        "scanner_unavailable": "internal_error",
        "authority_unavailable": "internal_error",
    }

    def __init__(self, code: str) -> None:
        if code not in self.PUBLIC:
            code = "authority_unavailable"
        self.code = code
        super().__init__(code)

    @property
    def public(self) -> str:
        return self.PUBLIC[self.code]


SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_RELATIVE = 4096


def relative_path(value: str) -> PurePosixPath:
    """Lexical gate for root-relative paths; '' is the root itself."""
    if not isinstance(value, str) or len(value.encode()) > MAX_RELATIVE:
        raise CatalogError("invalid_entry")
    if "\x00" in value or "\\" in value or value.startswith("/"):
        raise CatalogError("invalid_entry")
    parts = value.split("/") if value else []
    if any(part in {"", ".", ".."} for part in parts):
        raise CatalogError("invalid_entry")
    return PurePosixPath(value)


def encode_entry(root: UUID, relative: str) -> str:
    """Opaque id carrying the root and the root-relative path; never a host path."""
    if not isinstance(root, UUID):
        raise CatalogError("invalid_entry")
    relative_path(relative)
    return base64.urlsafe_b64encode(root.bytes + relative.encode()).decode().rstrip("=")


def decode_entry(entry_id: str) -> tuple[UUID, PurePosixPath]:
    if not isinstance(entry_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{22,6000}", entry_id):
        raise CatalogError("invalid_entry")
    try:
        raw = base64.urlsafe_b64decode(entry_id + "=" * (-len(entry_id) % 4))
        root, relative = UUID(bytes=raw[:16]), raw[16:].decode()
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise CatalogError("invalid_entry") from error
    if encode_entry(root, relative) != entry_id:
        raise CatalogError("invalid_entry")
    return root, relative_path(relative)


def sha256(value: str) -> str:
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise CatalogError("invalid_input")
    return value


def object_locator(digest: str) -> str:
    """Content-addressed, relative locator (REQ-ARTLAYOUT-002, REQ-DBSCHEMA-006)."""
    digest = sha256(digest)
    return f"objects/{digest[:2]}/{digest[2:4]}/{digest}"


ASSET_TRANSITIONS = {"ingesting": {"ready", "rejected"}, "ready": set(), "rejected": set()}
SET_TRANSITIONS = {"staging": {"published", "failed"}, "published": set(), "failed": set()}


def transition(machine: dict[str, set[str]], current: str, target: str) -> str:
    if current not in machine or target not in machine:
        raise CatalogError("invalid_input")
    if target not in machine[current]:
        raise CatalogError("transition_not_allowed")
    return target


@dataclass(frozen=True)
class ArtifactItem:
    name: str
    media_type: str
    sha256: str

    def __post_init__(self) -> None:
        relative_path(self.name)
        if not self.name or len(self.media_type) < 3:
            raise CatalogError("invalid_input")
        sha256(self.sha256)


@dataclass(frozen=True)
class LineageParent:
    kind: str
    id: UUID
    relation: str

    def __post_init__(self) -> None:
        if self.kind not in {"asset", "artifact_set"} or not self.relation:
            raise CatalogError("invalid_input")
