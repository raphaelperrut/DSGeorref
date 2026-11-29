"""HTTP use cases for EPIC-013: request a backup and validate a restore.

Direct mode runs the engine inside the request and the response carries the settled
state. Worker mode (EPIC-015) commits the queued row, hands its id to the maintenance
queue and returns the queued state. Authorization is decided by BC-002 on every call.
"""

import hashlib
import json
from collections.abc import Callable
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.backup.model import BackupError

from .registry import BackupRegistry, Record

Runner = Callable[[UUID], Record]
Submit = Callable[[str, UUID], None]


class Authorizer(Protocol):
    def authorize(self, credential: Any, operation: str, *, mutation: bool) -> UUID: ...


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _key(key: Any) -> str:
    if not isinstance(key, str) or not 16 <= len(key) <= 128 or not key.strip():
        raise BackupError("invalid_input")
    return key


class BackupService:
    def __init__(
        self, registry: BackupRegistry, access: Authorizer, run: Runner, validate: Runner
    ) -> None:
        self.registry, self.access, self.run, self.validate = registry, access, run, validate

    def create(self, credential: Any, key: str, classes: Any, label: Any) -> Record:
        key = _key(key)
        actor = self.access.authorize(credential, "backup:create", mutation=True)
        request = {"classes": classes, "label": label}
        earlier = self._prior("post_admin_backups", actor, key, request)
        if earlier is not None:
            return self._row("backup_sets", earlier)
        queued = self.registry.request(actor, classes, label)
        winner = self._claim("post_admin_backups", actor, key, request, queued["id"])
        if winner is not None:
            self.registry.fail(queued["id"], "superseded")
            return self._row("backup_sets", winner)
        return self.run(queued["id"])

    def check(self, credential: Any, key: str, backup: Any, profile: Any) -> Record:
        key = _key(key)
        if not isinstance(backup, UUID):
            raise BackupError("invalid_input")
        actor = self.access.authorize(credential, "restore:validate", mutation=True)
        request = {"backup": str(backup), "profile": profile}
        earlier = self._prior("post_admin_restores_validate", actor, key, request)
        if earlier is not None:
            return self._row("restore_validations", earlier)
        queued = self.registry.validation(actor, backup, profile)
        winner = self._claim("post_admin_restores_validate", actor, key, request, queued["id"])
        if winner is not None:
            self.registry.settle_validation(queued["id"], "failed", ["restore_failed"])
            return self._row("restore_validations", winner)
        return self.validate(queued["id"])

    def _prior(self, operation: str, actor: UUID, key: str, request: Record) -> UUID | None:
        with self.registry.uow() as store:
            row = store.get(
                "requests",
                {"operation": operation, "principal_id": actor, "key_hash": _digest(key)},
            )
        if row is None:
            return None
        if row["payload_hash"] != _digest(json.dumps(request, sort_keys=True)):
            raise BackupError("duplicate")
        outcome: UUID = row["outcome_id"]
        return outcome

    def _claim(
        self, operation: str, actor: UUID, key: str, request: Record, outcome: UUID
    ) -> UUID | None:
        """Record the key before the long work; a concurrent winner's outcome is returned."""
        try:
            with self.registry.uow() as store:
                store.insert(
                    "requests",
                    {
                        "operation": operation,
                        "principal_id": actor,
                        "key_hash": _digest(key),
                        "payload_hash": _digest(json.dumps(request, sort_keys=True)),
                        "outcome_id": outcome,
                        "created_at": store.now(),
                    },
                )
        except BackupError as error:
            if error.code != "duplicate":
                raise
            return self._prior(operation, actor, key, request)
        return None

    def _row(self, table: str, identifier: UUID) -> Record:
        with self.registry.uow() as store:
            row = store.get(table, {"id": identifier})
        if row is None:
            raise BackupError("backup_not_found")
        return row


def deferred(registry: BackupRegistry, submit: Submit) -> tuple[Runner, Runner]:
    """Runners for worker mode: publish the committed row's id, never run inline.

    A row the transport did not accept is settled as failed at once, so no request
    reports a queued operation that nobody will run.
    """

    def run(backup: UUID) -> Record:
        try:
            submit("backup", backup)
        except Exception:  # any transport failure; the row must not stay queued
            return registry.fail(backup, "dispatch:unavailable")
        return _current(registry, "backup_sets", backup)

    def validate(validation: UUID) -> Record:
        try:
            submit("restore_validation", validation)
        except Exception:  # any transport failure; the row must not stay queued
            return registry.settle_validation(validation, "failed", ["restore_failed"])
        return _current(registry, "restore_validations", validation)

    return run, validate


def queued_only(registry: BackupRegistry, table: str, work: Runner) -> Callable[[UUID], str]:
    """Worker-side handler: only a queued row runs; a redelivery is acknowledged as-is."""

    def handle(identifier: UUID) -> str:
        if _current(registry, table, identifier)["state"] != "queued":
            return "duplicate"
        try:
            work(identifier)
        except BackupError:
            if _current(registry, table, identifier)["state"] == "queued":
                raise
            return "duplicate"  # a concurrent delivery took the row first
        return "ran"

    return handle


def _current(registry: BackupRegistry, table: str, identifier: UUID) -> Record:
    with registry.uow() as store:
        row = store.get(table, {"id": identifier})
    if row is None:
        raise BackupError("backup_not_found")
    return row
