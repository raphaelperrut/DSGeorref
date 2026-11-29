"""BC-013 backup registry: lifecycle, restore validations, retention and readiness.

The Lote 2 engine produces dumps and object lists; this service only records
authoritative state, always with its outbox event in the same transaction.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.backup.model import (
    BACKUP,
    FINDINGS,
    MANIFEST_VERSION,
    VALIDATION,
    BackupError,
    Manifest,
    RetentionPolicy,
    classes,
    transition,
)

Record = dict[str, Any]


class BackupStore(Protocol):
    def now(self) -> datetime: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def rows(self, query: str, values: Record | None = None) -> list[Record]: ...
    def insert(self, table: str, record: Record) -> None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...


UnitOfWork = Callable[[], AbstractContextManager[BackupStore]]


class BackupRegistry:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    def request(self, actor: UUID, requested: Any = None, label: Any = None) -> Record:
        selected = classes(requested)
        if label is not None and (not isinstance(label, str) or len(label) > 160):
            raise BackupError("invalid_input")
        with self.uow() as store:
            now = store.now()
            backup = store.new_id()
            row: Record = {
                "id": backup,
                "label": label,
                "classes": selected,
                "state": "queued",
                "requested_by": actor,
                "revision": 1,
                "created_at": now,
                "updated_at": now,
            }
            store.insert("backup_sets", row)
            self._event(store, "BackupQueued", backup, {"classes": selected}, now)
            return row

    def start(self, backup: UUID) -> Record:
        return self._move(backup, "running", {})

    def complete(self, backup: UUID, manifest: Manifest) -> Record:
        if manifest.backup_set_id != backup:
            raise BackupError("invalid_input")
        return self._move(
            backup,
            "complete",
            {
                "manifest": manifest.document(),
                "manifest_sha256": manifest.digest(),
                "manifest_version": MANIFEST_VERSION,
            },
        )

    def fail(self, backup: UUID, reason: str) -> Record:
        if not isinstance(reason, str) or not reason:
            raise BackupError("invalid_input")
        return self._move(backup, "failed", {"failure_reason": reason[:500]})

    def recover(self, older_than: timedelta) -> list[UUID]:
        """Fail queued or running backups left behind by a crashed engine."""
        with self.uow() as store:
            stale = store.rows(
                """SELECT id FROM provenance.backup_sets WHERE state IN ('queued','running')
                   AND updated_at < :cutoff ORDER BY created_at FOR UPDATE SKIP LOCKED""",
                {"cutoff": store.now() - older_than},
            )
        for row in stale:
            self.fail(row["id"], "interrupted")
        return [row["id"] for row in stale]

    def _move(self, backup: UUID, target: str, changes: Record) -> Record:
        with self.uow() as store:
            row = store.get("backup_sets", {"id": backup}, lock=True)
            if row is None:
                raise BackupError("backup_not_found")
            transition(BACKUP, row["state"], target)
            now = store.now()
            update = {
                "state": target,
                "revision": row["revision"] + 1,
                "updated_at": now,
                **changes,
            }
            store.update("backup_sets", {"id": backup, "revision": row["revision"]}, update)
            self._event(store, f"Backup{target.capitalize()}", backup, {"state": target}, now)
            return {**row, **update}

    def validation(self, actor: UUID, backup: UUID, target_profile: Any = None) -> Record:
        if target_profile is not None and (
            not isinstance(target_profile, str) or not target_profile
        ):
            raise BackupError("invalid_input")
        with self.uow() as store:
            if store.get("backup_sets", {"id": backup}) is None:
                raise BackupError("backup_not_found")
            now = store.now()
            validation = store.new_id()
            row: Record = {
                "id": validation,
                "backup_set_id": backup,
                "target_profile": target_profile,
                "state": "queued",
                "findings": [],
                "requested_by": actor,
                "revision": 1,
                "created_at": now,
                "updated_at": now,
            }
            store.insert("restore_validations", row)
            payload = {"backup": str(backup)}
            self._event(store, "RestoreValidationQueued", validation, payload, now)
            return row

    def settle_validation(self, validation: UUID, target: str, findings: list[str]) -> Record:
        if any(item not in FINDINGS for item in findings):
            raise BackupError("invalid_input")
        if bool(findings) != (target == "failed"):
            raise BackupError("invalid_input")
        with self.uow() as store:
            row = store.get("restore_validations", {"id": validation}, lock=True)
            if row is None:
                raise BackupError("backup_not_found")
            now, revision = store.now(), row["revision"]
            if target != "running" and row["state"] == "queued":
                transition(VALIDATION, "queued", "running")
                store.update(
                    "restore_validations",
                    {"id": validation, "revision": revision},
                    {"state": "running", "revision": revision + 1, "updated_at": now},
                )
                row, revision = {**row, "state": "running"}, revision + 1
            transition(VALIDATION, row["state"], target)
            update = {
                "state": target,
                "findings": sorted(findings),
                "revision": revision + 1,
                "updated_at": now,
            }
            store.update("restore_validations", {"id": validation, "revision": revision}, update)
            self._event(
                store,
                f"RestoreValidation{target.capitalize()}",
                validation,
                {"findings": sorted(findings)},
                now,
            )
            return {**row, **update}

    def restore_demonstrated(self) -> bool:
        """REQ-EPIC-039: a non-deleted complete backup has a passed restore validation."""
        with self.uow() as store:
            return bool(self._protected(store))

    def set_policy(self, actor: UUID, policy: RetentionPolicy) -> Record:
        with self.uow() as store:
            current = store.get("retention_policies", {"backup_class": "instance"}, lock=True)
            now = store.now()
            row: Record = {
                "keep_last": policy.keep_last,
                "max_age_days": policy.max_age_days,
                "updated_by": actor,
                "updated_at": now,
            }
            if current is None:
                row = {"backup_class": "instance", "revision": 1, **row}
                store.insert("retention_policies", row)
            else:
                row = {**row, "revision": current["revision"] + 1}
                store.update(
                    "retention_policies",
                    {"backup_class": "instance", "revision": current["revision"]},
                    row,
                )
            self._event(store, "RetentionPolicyChanged", actor, {"keepLast": policy.keep_last}, now)
            return row

    def apply_retention(self, actor: UUID | None) -> list[UUID]:
        """Soft-delete expired complete backups with an audited event per deletion."""
        with self.uow() as store:
            policy_row = store.get("retention_policies", {"backup_class": "instance"}, lock=True)
            if policy_row is None:
                return []
            policy = RetentionPolicy(policy_row["keep_last"], policy_row["max_age_days"])
            complete = store.rows(
                """SELECT id, created_at, revision FROM provenance.backup_sets
                   WHERE state = 'complete' AND deleted_at IS NULL FOR UPDATE"""
            )
            now = store.now()
            doomed = policy.expired(
                [(r["id"], r["created_at"]) for r in complete], self._protected(store), now
            )
            revisions = {r["id"]: r["revision"] for r in complete}
            for backup in doomed:
                store.update(
                    "backup_sets",
                    {"id": backup, "revision": revisions[backup]},
                    {"deleted_at": now, "revision": revisions[backup] + 1, "updated_at": now},
                )
                store.insert(
                    "retention_events",
                    {
                        "id": store.new_id(),
                        "backup_set_id": backup,
                        "action": "deleted",
                        "reason": "retention_policy",
                        "policy_revision": policy_row["revision"],
                        "actor_id": actor,
                        "occurred_at": now,
                    },
                )
                self._event(store, "BackupDeleted", backup, {"reason": "retention_policy"}, now)
            return doomed

    def _protected(self, store: BackupStore) -> UUID | None:
        rows = store.rows(
            """SELECT b.id FROM provenance.backup_sets b
               JOIN provenance.restore_validations v ON v.backup_set_id = b.id
               WHERE b.state = 'complete' AND b.deleted_at IS NULL AND v.state = 'passed'
               ORDER BY b.created_at DESC LIMIT 1"""
        )
        return rows[0]["id"] if rows else None

    def _event(
        self, store: BackupStore, kind: str, aggregate: UUID, payload: Record, at: datetime
    ) -> None:
        store.insert(
            "outbox",
            {
                "id": store.new_id(),
                "kind": kind,
                "aggregate_id": aggregate,
                "payload": payload,
                "payload_version": "1",
                "created_at": at,
                "published_at": None,
            },
        )
