"""Persistent idempotency for BC-003 mutations (REQ-RUN-007)."""

import hashlib
import json
from typing import Any
from uuid import UUID

from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError

from .service import CatalogStore

MIN_KEY, MAX_KEY = 16, 128


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def key_of(key: Any) -> str:
    if not isinstance(key, str) or not MIN_KEY <= len(key) <= MAX_KEY or not key.strip():
        raise CatalogError("invalid_input")
    return key


def prior(
    store: CatalogStore, operation: str, actor: UUID, key: str, payload: dict[str, Any]
) -> UUID | None:
    """Outcome of an earlier identical request; a different request with the key conflicts."""
    row = store.get(
        "requests", {"operation": operation, "principal_id": actor, "key_hash": _digest(key)}
    )
    if row is None:
        return None
    if row["payload_hash"] != _digest(json.dumps(payload, sort_keys=True, default=str)):
        raise CatalogError("duplicate")
    outcome: UUID = row["outcome_id"]
    return outcome


def remember(
    store: CatalogStore,
    operation: str,
    actor: UUID,
    key: str,
    payload: dict[str, Any],
    outcome: UUID,
) -> None:
    store.insert(
        "requests",
        {
            "operation": operation,
            "principal_id": actor,
            "key_hash": _digest(key),
            "payload_hash": _digest(json.dumps(payload, sort_keys=True, default=str)),
            "outcome_id": outcome,
            "created_at": store.now(),
        },
    )
