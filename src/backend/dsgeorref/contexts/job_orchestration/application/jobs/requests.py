"""Persistent idempotency of commands (REQ-RUN-007), shared by jobs and quotas (EPIC-068).

A command runs once per (operation, principal, key): a repeat with the same payload
replays the outcome, another payload is a `duplicate`. The request row is written in the
transaction of the command, so the effect and its key commit together.
"""

import hashlib
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

Record = dict[str, Any]
MIN_KEY, MAX_KEY = 16, 128
# A concurrent request with the same key may commit first; each round re-reads it.
ATTEMPTS = 3


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def checked_key(key: Any) -> str:
    if not isinstance(key, str) or not MIN_KEY <= len(key) <= MAX_KEY or not key.strip():
        raise JobError("invalid_input")
    return key


def idempotent(
    uow: Callable[[], AbstractContextManager[Any]],
    operation: str,
    actor: UUID,
    key: str,
    request: Record,
    action: Callable[[Any], Record],
    replay: Callable[[Any, Any], Record],
    outcome: str = "id",
) -> Record:
    """`action` runs the command and returns its row; `replay` reads the row of an earlier
    outcome; `outcome` names the field of the row that identifies it."""
    payload_hash = digest(json.dumps(request, sort_keys=True))
    identity = {"operation": operation, "principal_id": actor, "key_hash": digest(key)}
    for _attempt in range(ATTEMPTS):
        try:
            with uow() as store:
                earlier = store.get("requests", identity)
                if earlier is not None:
                    if earlier["payload_hash"] != payload_hash:
                        raise JobError("duplicate")
                    return replay(store, earlier["outcome_id"])
                row = action(store)
                store.insert(
                    "requests",
                    {
                        **identity,
                        "payload_hash": payload_hash,
                        "outcome_id": row[outcome],
                        "created_at": store.now(),
                    },
                )
                return row
        except JobError:
            # A concurrent twin may have committed the same key while this attempt ran:
            # its insert collides (duplicate), or its effect makes this one invalid
            # (a second resume of the same job). Replay its outcome next round
            # (REQ-RUN-007); without such a twin the error stands.
            if _replayable(uow, identity, payload_hash) is None:
                raise
    raise JobError("duplicate")


def _replayable(
    uow: Callable[[], AbstractContextManager[Any]], identity: Record, payload_hash: str
) -> Record | None:
    with uow() as store:
        earlier = store.get("requests", identity)
    return earlier if earlier is not None and earlier["payload_hash"] == payload_hash else None
