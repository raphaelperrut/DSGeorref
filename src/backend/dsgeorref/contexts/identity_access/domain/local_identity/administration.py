"""EPIC-011 drain state machine and command validation (policy 1.2.0)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from .models import Denied

INITIAL = "accepted"
TRANSITIONS: dict[str, frozenset[str]] = {
    "accepted": frozenset({"draining", "failed"}),
    "draining": frozenset({"drained", "failed"}),
    "drained": frozenset(),
    "failed": frozenset(),
}
ACTIVE = frozenset({"accepted", "draining"})
MIN_DEADLINE, MAX_DEADLINE = 30, 86400
MAX_REASON = 500
MIN_KEY, MAX_KEY = 16, 128


@dataclass(frozen=True)
class DrainCommand:
    deadline_seconds: int
    reason: str | None

    @classmethod
    def parse(cls, deadline_seconds: Any, reason: Any) -> "DrainCommand":
        if type(deadline_seconds) is not int:
            raise Denied("validation_failed")
        if not MIN_DEADLINE <= deadline_seconds <= MAX_DEADLINE:
            raise Denied("validation_failed")
        if reason is not None and (not isinstance(reason, str) or len(reason) > MAX_REASON):
            raise Denied("validation_failed")
        return cls(deadline_seconds, reason)

    def fingerprint(self) -> dict[str, Any]:
        # Every parameter with effect on the result takes part in the replay fingerprint.
        return {"deadlineSeconds": self.deadline_seconds, "reason": self.reason}


@dataclass(frozen=True)
class Drain:
    id: UUID
    requested_by: UUID
    state: str
    revision: int
    deadline: datetime
    created_at: datetime
    updated_at: datetime
    policy_version: str
    correlation_id: UUID

    def next(self, target: str) -> "Drain | None":
        """Return the transitioned drain, None for a redelivered no-op, or deny."""
        if target not in TRANSITIONS:
            raise Denied("validation_failed")
        if target == self.state:
            return None
        if target not in TRANSITIONS[self.state]:
            raise Denied("precondition_failed")
        return Drain(**{**self.__dict__, "state": target, "revision": self.revision + 1})

    def view(self) -> dict[str, str]:
        return {
            "operationId": str(self.id),
            "state": self.state,
            "deadline": self.deadline.isoformat(),
        }


def valid_key(key: Any) -> str:
    if not isinstance(key, str) or not MIN_KEY <= len(key) <= MAX_KEY or not key.strip():
        raise Denied("validation_failed")
    return key
