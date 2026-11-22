"""BC-010 job model: states, transitions, outcome and TaskEnvelope (EPIC-014).

Pure domain: no I/O. The same transition tables are enforced again by the
PostgreSQL triggers of schema `jobs`, which stays the authority (ADR-037).
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar
from uuid import UUID

JOB_TRANSITIONS: Mapping[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelling", "cancelled", "failed"}),
    "running": frozenset({"cancelling", "succeeded", "partial", "failed"}),
    "cancelling": frozenset({"cancelled", "succeeded", "partial", "failed"}),
    "partial": frozenset({"queued"}),
    "failed": frozenset({"queued"}),
    "cancelled": frozenset(),
    "succeeded": frozenset(),
}
UNIT_TRANSITIONS: Mapping[str, frozenset[str]] = {
    "pending": frozenset({"running", "cancelled"}),
    "running": frozenset({"pending", "succeeded", "failed", "cancelled", "quarantined"}),
    "failed": frozenset({"pending"}),
    "succeeded": frozenset(),
    "cancelled": frozenset(),
    "quarantined": frozenset(),
}
JOB_TERMINAL = frozenset({"cancelled", "succeeded", "partial", "failed"})
EXECUTION_MODES = frozenset({"direct", "worker"})
RESOURCE_CLASSES = frozenset({"interactive", "standard", "batch", "gpu"})
ENVELOPE_VERSION = "1.0.0"


class JobError(Exception):
    """Typed domain failure; transports map `code` to Problem Details (REQ-RUN-006)."""

    PUBLIC: ClassVar[dict[str, str]] = {
        "invalid_input": "validation_failed",
        "project_not_found": "not_found",
        "plan_not_found": "not_found",
        "job_not_found": "not_found",
        "transition_not_allowed": "conflict",
        "stale_revision": "precondition_failed",
        "lease_lost": "conflict",
        "duplicate": "conflict",
        "plan_authority_unavailable": "internal_error",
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


def transition(table: Mapping[str, frozenset[str]], current: str, target: str) -> str:
    if target not in table.get(current, frozenset()):
        raise JobError("transition_not_allowed")
    return target


@dataclass(frozen=True)
class UnitSpec:
    """One work unit of a plan: what runs and on which resource class, never its data."""

    kind: str
    payload_ref: str
    resource_class: str

    def __post_init__(self) -> None:
        if not self.kind or not self.payload_ref or self.resource_class not in RESOURCE_CLASSES:
            raise JobError("invalid_input")


@dataclass(frozen=True)
class Plan:
    plan_id: UUID
    version: str
    units: tuple[UnitSpec, ...]

    def __post_init__(self) -> None:
        if not self.version or not self.units:
            raise JobError("invalid_input")


def outcome(unit_states: Iterable[str], cancel_requested: bool) -> str | None:
    """Job outcome once no unit is pending or running; None while work remains."""
    states = list(unit_states)
    if not states or any(state in {"pending", "running"} for state in states):
        return None
    succeeded = sum(state == "succeeded" for state in states)
    if succeeded == len(states):
        return "succeeded"
    if cancel_requested and succeeded == 0:
        return "cancelled"
    return "partial" if succeeded else "failed"


def progress(unit_states: Iterable[str]) -> float:
    """Share of units that finished (any terminal or failed state), in [0, 1]."""
    states = list(unit_states)
    if not states:
        return 0.0
    done = sum(state not in {"pending", "running"} for state in states)
    return round(done / len(states), 6)


def task_envelope(
    *,
    task_id: UUID,
    job_id: UUID,
    work_unit_id: UUID,
    attempt_id: UUID,
    kind: str,
    payload_ref: str,
    idempotency_key: str,
    resource_class: str,
    traceparent: str | None = None,
) -> dict[str, Any]:
    """REQ-WORKER-001: identifiers, version and technical context only (task-envelope 1.0.0)."""
    if len(idempotency_key) < 16 or resource_class not in RESOURCE_CLASSES:
        raise JobError("invalid_input")
    if not kind or not payload_ref:
        raise JobError("invalid_input")
    envelope: dict[str, Any] = {
        "schema_version": ENVELOPE_VERSION,
        "task_id": str(task_id),
        "job_id": str(job_id),
        "work_unit_id": str(work_unit_id),
        "attempt_id": str(attempt_id),
        "kind": kind,
        "payload_ref": payload_ref,
        "idempotency_key": idempotency_key,
        "resource_class": resource_class,
    }
    if traceparent is not None:
        envelope["traceparent"] = traceparent
    return envelope


FAILURE_CLASSES = frozenset({"transient", "permanent", "poison", "lease_expired"})


@dataclass(frozen=True)
class RetryPolicy:
    """REQ-WORKER-006: retry by domain taxonomy; poison work goes to quarantine."""

    max_attempts: int = 3
    backoff_base: int = 5
    backoff_cap: int = 300

    @classmethod
    def load(cls, document: Mapping[str, Any]) -> "RetryPolicy":
        backoff = document["backoff_seconds"]
        values = (document["max_attempts"], backoff["base"], backoff["cap"])
        if any(type(value) is not int or value < 1 for value in values) or values[2] < values[1]:
            raise JobError("invalid_input")
        return cls(*values)

    def decide(self, failure_class: str, attempts: int) -> tuple[str, int]:
        """(next unit state, seconds before it may run again)."""
        if failure_class not in FAILURE_CLASSES:
            raise JobError("invalid_input")
        if failure_class == "poison":
            return "quarantined", 0
        if failure_class == "permanent" or attempts >= self.max_attempts:
            return "failed", 0
        return "pending", min(self.backoff_cap, self.backoff_base * 2 ** (attempts - 1))


MAX_MESSAGE_BYTES = 262144
ENVELOPE_IDS = ("task_id", "job_id", "work_unit_id", "attempt_id")
ENVELOPE_TEXT = ("kind", "payload_ref", "idempotency_key", "resource_class")
ENVELOPE_OPTIONAL = ("traceparent", "not_before", "deadline")


def _absolute_path(value: str) -> bool:
    lowered = value.lower()
    return (
        value.startswith(("/", "\\", "~"))
        or lowered.startswith("file:")
        or (len(value) > 2 and value[1] == ":" and value[2] in "\\/")
    )


def check_envelope(envelope: Any) -> dict[str, Any]:
    """REQ-EPIC-015: a task message is a small TaskEnvelope 1.0.0 and nothing else.

    Raises JobError("invalid_input") for anything else: unknown or missing fields,
    non-text values, bad identifiers, oversized messages or absolute host paths.
    """
    if not (isinstance(envelope, Mapping) and _well_formed(envelope) and _safe(envelope)):
        raise JobError("invalid_input")
    return dict(envelope)


def _well_formed(envelope: Mapping[str, Any]) -> bool:
    allowed = {"schema_version", *ENVELOPE_IDS, *ENVELOPE_TEXT, *ENVELOPE_OPTIONAL}
    required = {"schema_version", *ENVELOPE_IDS, *ENVELOPE_TEXT}
    if not required <= set(envelope) <= allowed:
        return False
    if not all(isinstance(value, str) and value.isprintable() for value in envelope.values()):
        return False
    try:
        for field in ENVELOPE_IDS:
            UUID(envelope[field])
    except ValueError:
        return False
    return (
        envelope["schema_version"] == ENVELOPE_VERSION
        and envelope["resource_class"] in RESOURCE_CLASSES
        and len(envelope["idempotency_key"]) >= 16
        and bool(envelope["kind"])
        and bool(envelope["payload_ref"])
    )


def _safe(envelope: Mapping[str, Any]) -> bool:
    if any(_absolute_path(value) for value in envelope.values()):
        return False
    return len(json.dumps(dict(envelope)).encode()) <= MAX_MESSAGE_BYTES
