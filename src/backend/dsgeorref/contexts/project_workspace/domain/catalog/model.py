"""BC-003 catalog model: opaque entry identifiers, content identity and state machines.

Pure domain: no I/O. Filesystem resolution and persistence live in adapters.
"""

import base64
import binascii
import re
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath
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
        "lots_in_progress": "conflict",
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


def host_parts(root: str, text: str) -> str | None:
    """The address a person typed, relative to the root; None when it is not inside it.

    Written as in the root's own system: in Windows, `e:/Fotos` is inside `E:\\`."""
    kind = PureWindowsPath if re.match(r"[A-Za-z]:", root) else PurePosixPath
    typed = kind(text.strip().strip('"'))
    if not typed.is_absolute() or ".." in typed.parts or not typed.is_relative_to(kind(root)):
        return None
    return "/".join(typed.relative_to(kind(root)).parts)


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


PHOTO_TYPES = ("ast10", "other")


@dataclass(frozen=True)
class PhotoDefaults:
    """What a project says of its photos, for each new lot to begin with."""

    photo_type: str
    gsd_m: float
    decade: int

    def __post_init__(self) -> None:
        numbers = isinstance(self.gsd_m, int | float) and not isinstance(self.gsd_m, bool)
        if self.photo_type not in PHOTO_TYPES or not numbers or not 0.05 <= self.gsd_m <= 50:
            raise CatalogError("invalid_input")
        if type(self.decade) is not int or self.decade % 10 or not 1910 <= self.decade <= 2030:
            raise CatalogError("invalid_input")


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
