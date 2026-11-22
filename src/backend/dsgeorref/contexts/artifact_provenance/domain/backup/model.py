"""BC-013 backup model: states, canonical manifest and the retention decision. Pure domain."""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, ClassVar
from uuid import UUID


class BackupError(Exception):
    """Typed domain failure; transports map `public` to Problem Details."""

    PUBLIC: ClassVar[dict[str, str]] = {
        "invalid_input": "validation_failed",
        "backup_not_found": "not_found",
        "transition_not_allowed": "precondition_failed",
        "duplicate": "conflict",
        "immutable": "conflict",
        "authority_unavailable": "internal_error",
    }

    def __init__(self, code: str) -> None:
        self.code = code if code in self.PUBLIC else "authority_unavailable"
        super().__init__(self.code)

    @property
    def public(self) -> str:
        return self.PUBLIC[self.code]


CLASSES = ("database", "workspace_objects")
BACKUP = {
    "queued": {"running", "failed"},
    "running": {"complete", "failed"},
    "complete": set(),
    "failed": set(),
}
VALIDATION = {
    "queued": {"running", "failed"},
    "running": {"passed", "failed"},
    "passed": set(),
    "failed": set(),
}
FINDINGS = frozenset(
    {
        "backup_not_complete",
        "backup_deleted",
        "manifest_digest_mismatch",
        "database_digest_mismatch",
        "object_missing",
        "object_digest_mismatch",
        "schema_head_unknown",
        "restore_failed",
    }
)
SHA256 = re.compile(r"^[0-9a-f]{64}$")
MANIFEST_VERSION = "1"


def transition(machine: dict[str, set[str]], current: str, target: str) -> str:
    if current not in machine or target not in machine:
        raise BackupError("invalid_input")
    if target not in machine[current]:
        raise BackupError("transition_not_allowed")
    return target


def classes(requested: Any) -> list[str]:
    if requested is None:
        return list(CLASSES)
    if (
        not isinstance(requested, list)
        or not requested
        or any(item not in CLASSES for item in requested)
        or len(set(requested)) != len(requested)
    ):
        raise BackupError("invalid_input")
    return [item for item in CLASSES if item in requested]


def canonical(document: dict[str, Any]) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def object_list_digest(digests: Sequence[str]) -> str:
    """SHA-256 over the sorted, newline-joined object hashes captured in the snapshot."""
    if any(not SHA256.fullmatch(item) for item in digests):
        raise BackupError("invalid_input")
    return hashlib.sha256("\n".join(sorted(digests)).encode()).hexdigest()


@dataclass(frozen=True)
class Manifest:
    backup_set_id: UUID
    watermark: datetime
    classes: tuple[str, ...]
    database: dict[str, Any]
    objects: dict[str, Any]
    schema_heads: dict[str, str]

    def __post_init__(self) -> None:
        if self.watermark.tzinfo is None or not self.classes:
            raise BackupError("invalid_input")
        if "database" in self.classes and not SHA256.fullmatch(str(self.database.get("sha256"))):
            raise BackupError("invalid_input")
        if "workspace_objects" in self.classes and not SHA256.fullmatch(
            str(self.objects.get("list_sha256"))
        ):
            raise BackupError("invalid_input")

    def document(self) -> dict[str, Any]:
        return {
            "version": MANIFEST_VERSION,
            "backup_set_id": str(self.backup_set_id),
            "watermark": self.watermark.isoformat(),
            "classes": list(self.classes),
            "database": self.database,
            "objects": self.objects,
            "schema_heads": dict(sorted(self.schema_heads.items())),
        }

    def digest(self) -> str:
        return hashlib.sha256(canonical(self.document())).hexdigest()


def verify_manifest(document: dict[str, Any], expected: str) -> bool:
    return hashlib.sha256(canonical(document)).hexdigest() == expected


@dataclass(frozen=True)
class RetentionPolicy:
    keep_last: int
    max_age_days: int | None

    def __post_init__(self) -> None:
        if type(self.keep_last) is not int or self.keep_last < 1:
            raise BackupError("invalid_input")
        if self.max_age_days is not None and (
            type(self.max_age_days) is not int or self.max_age_days < 1
        ):
            raise BackupError("invalid_input")

    def expired(
        self, complete: Sequence[tuple[UUID, datetime]], protected: UUID | None, now: datetime
    ) -> list[UUID]:
        """Complete backups to delete: beyond keep_last, or older than max_age.

        The newest backup with a passed restore validation is never deleted.
        """
        ordered = sorted(complete, key=lambda item: item[1], reverse=True)
        cutoff = now - timedelta(days=self.max_age_days) if self.max_age_days else None
        doomed = []
        for index, (identifier, created) in enumerate(ordered):
            too_many = index >= self.keep_last
            too_old = cutoff is not None and created < cutoff and index > 0
            if (too_many or too_old) and identifier != protected:
                doomed.append(identifier)
        return doomed
