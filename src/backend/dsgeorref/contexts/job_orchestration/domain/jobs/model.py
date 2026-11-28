"""BC-010 job model: states, transitions, outcome and TaskEnvelope (EPIC-014).

Pure domain: no I/O. The same transition tables are enforced again by the
PostgreSQL triggers of schema `jobs`, which stays the authority (ADR-037).
"""

import json
import random
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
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
    # A later stage of an item waits, never offered, until the stage before it succeeds.
    "blocked": frozenset({"pending", "cancelled"}),
    "pending": frozenset({"running", "cancelled"}),
    "running": frozenset({"pending", "succeeded", "failed", "cancelled", "quarantined"}),
    "failed": frozenset({"pending"}),
    "succeeded": frozenset(),
    "cancelled": frozenset(),
    "quarantined": frozenset(),
}
# EPIC-018: an item (one image of the batch) is a chain of stages; its state is derived.
ITEM_TRANSITIONS: Mapping[str, frozenset[str]] = {
    "pending": frozenset({"running", "cancelled"}),
    "running": frozenset({"succeeded", "failed", "cancelled"}),
    "failed": frozenset({"running"}),
    "succeeded": frozenset(),
    "cancelled": frozenset(),
}
ITEM_OPEN = frozenset({"pending", "running"})
UNIT_OPEN = frozenset({"pending", "running"})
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


MAX_ITEM_KEY = 256


@dataclass(frozen=True)
class UnitSpec:
    """One stage of a plan: what runs and on which resource class, never its data.

    `item` names the image (or other input) the stage belongs to (EPIC-018). The
    stages of one item run in plan order, each after the one before it succeeded.
    """

    kind: str
    payload_ref: str
    resource_class: str
    item: str | None = None

    def __post_init__(self) -> None:
        if not self.kind or not self.payload_ref or self.resource_class not in RESOURCE_CLASSES:
            raise JobError("invalid_input")
        if self.item is not None and not _item_key(self.item):
            raise JobError("invalid_input")


def _item_key(value: Any) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= MAX_ITEM_KEY
        and value.isprintable()
        and value == value.strip()
        and not _absolute_path(value)
    )


@dataclass(frozen=True)
class Plan:
    plan_id: UUID
    version: str
    units: tuple[UnitSpec, ...]

    def __post_init__(self) -> None:
        if not self.version or not self.units:
            raise JobError("invalid_input")
        keyed = {unit.item is not None for unit in self.units}
        if len(keyed) != 1:
            # Either every stage names its item or none does (one item per unit).
            raise JobError("invalid_input")

    def items(self) -> list[tuple[str, list[UnitSpec]]]:
        """(item key, its stages in order), items in order of first appearance."""
        chains: dict[str, list[UnitSpec]] = {}
        for position, unit in enumerate(self.units):
            chains.setdefault(unit.item or f"unit-{position}", []).append(unit)
        return list(chains.items())


def item_state(units: Iterable[Mapping[str, Any]]) -> str:
    """State of an item from its stages (each a mapping with `state` and `attempts`).

    Open while a stage can still run; then succeeded when every stage did, failed
    when one failed or was quarantined (later stages stay blocked), else cancelled.
    """
    rows = list(units)
    states = [row["state"] for row in rows]
    if not states:
        raise JobError("invalid_input")
    if all(state == "succeeded" for state in states):
        return "succeeded"
    if any(state in UNIT_OPEN for state in states):
        started = any(row["attempts"] > 0 or row["state"] == "succeeded" for row in rows)
        return "running" if started else "pending"
    if any(state in {"failed", "quarantined"} for state in states):
        return "failed"
    return "cancelled"


def outcome(item_states: Iterable[str], cancel_requested: bool) -> str | None:
    """Job outcome once no item is open; None while work remains (REQ-BEX-003).

    Each image keeps its own verdict; the job is succeeded, partial or failed by
    how many items succeeded, and cancelled when nothing succeeded after a request.
    """
    states = list(item_states)
    if not states or any(state in ITEM_OPEN for state in states):
        return None
    succeeded = sum(state == "succeeded" for state in states)
    if succeeded == len(states):
        return "succeeded"
    if cancel_requested and succeeded == 0:
        return "cancelled"
    return "partial" if succeeded else "failed"


def progress(items: Iterable[tuple[str, Iterable[str]]]) -> float:
    """Share of work units done, in [0, 1] (ADR-040): (item state, its unit states).

    A unit is done once it is no longer open; the blocked stages of an item that
    already ended count as done, since they will not run in this run.
    """
    done = total = 0
    for state, unit_states in items:
        units = list(unit_states)
        total += len(units)
        if state not in ITEM_OPEN:
            done += len(units)
        else:
            done += sum(unit not in UNIT_OPEN | {"blocked"} for unit in units)
    return round(done / total, 6) if total else 0.0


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


_SYSTEM_RANDOM = random.SystemRandom()


@dataclass(frozen=True)
class RetryPolicy:
    """REQ-WORKER-006 / REQ-EPIC-016: retry only classified transient failures.

    `attempts` is the attempt count of the current run (attempts - retry_base), so a
    resume grants a fresh budget. Backoff carries jitter (ADR-038); `uniform` returns a
    number in [0, 1) and is injectable so tests can pin it.
    """

    max_attempts: int = 3
    backoff_base: int = 5
    backoff_cap: int = 300
    jitter_ratio: float = 0.2
    uniform: Callable[[], float] = field(default=_SYSTEM_RANDOM.random, compare=False)

    @classmethod
    def load(
        cls, document: Mapping[str, Any], uniform: Callable[[], float] | None = None
    ) -> "RetryPolicy":
        backoff = document["backoff_seconds"]
        values = (document["max_attempts"], backoff["base"], backoff["cap"])
        if any(type(value) is not int or value < 1 for value in values) or values[2] < values[1]:
            raise JobError("invalid_input")
        ratio = document["jitter"]["ratio"]
        if type(ratio) not in (int, float) or not 0 <= ratio < 1:
            raise JobError("invalid_input")
        return cls(*values, float(ratio), uniform or _SYSTEM_RANDOM.random)

    def decide(self, failure_class: str, attempts: int) -> tuple[str, int]:
        """(next unit state, seconds before it may run again)."""
        if failure_class not in FAILURE_CLASSES:
            raise JobError("invalid_input")
        if failure_class == "poison":
            return "quarantined", 0
        if failure_class == "permanent" or attempts >= self.max_attempts:
            return "failed", 0
        return "pending", self.backoff(attempts)

    def backoff(self, attempts: int) -> int:
        delay = min(self.backoff_cap, self.backoff_base * 2 ** (attempts - 1))
        factor = 1 - self.jitter_ratio + 2 * self.jitter_ratio * self.uniform()
        scaled: int = round(delay * factor)
        return max(1, min(self.backoff_cap, scaled))


MAX_REF_LENGTH = 1024


def check_ref(value: Any) -> str:
    """A result or checkpoint reference: short printable text, never an absolute host path."""
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= MAX_REF_LENGTH
        or not value.isprintable()
        or _absolute_path(value)
    ):
        raise JobError("invalid_input")
    return value


def check_digest(value: Any) -> str:
    if not isinstance(value, str) or len(value) != 64 or set(value) - set("0123456789abcdef"):
        raise JobError("invalid_input")
    return value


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
