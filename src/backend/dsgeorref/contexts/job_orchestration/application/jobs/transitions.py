"""Shared job mutations inside one transaction: state, progress, events, outbox, readiness.

Callers hold the job row lock (FOR UPDATE) before using these helpers, so the event
sequence and the derived outcome are computed against a stable job.
"""

from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JOB_TERMINAL,
    JOB_TRANSITIONS,
    JobError,
    check_envelope,
    outcome,
    progress,
    task_envelope,
    transition,
)

Record = dict[str, Any]
EVENT_VERSION = "1.0.0"
ENVELOPE_VERSION = "1.0.0"


class Store(Protocol):
    def now(self) -> datetime: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def insert(self, table: str, record: Record) -> None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...
    def units(self, job_id: UUID, *, lock: bool = False) -> list[Record]: ...
    def next_sequence(self, job_id: UUID) -> int: ...


def event_document(row: Record) -> dict[str, Any]:
    """job-event 1.0.0, as published through the outbox."""
    return {
        "schema_version": EVENT_VERSION,
        "event_id": str(row["id"]),
        "job_id": str(row["job_id"]),
        "sequence": row["sequence"],
        "event_type": row["type"],
        "occurred_at": row["occurred_at"].isoformat(),
        "payload": row["payload"],
    }


def outbox(
    store: Store, kind: str, aggregate: UUID, payload: Record, now: datetime, **at: Any
) -> None:
    store.insert(
        "outbox",
        {
            "id": store.new_id(),
            "kind": kind,
            "aggregate_id": aggregate,
            "payload": payload,
            "payload_version": EVENT_VERSION if kind == "JobEvent" else ENVELOPE_VERSION,
            "created_at": now,
            "available_at": at.get("available_at", now),
            "published_at": None,
        },
    )


def event(store: Store, job_id: UUID, kind: str, payload: Record, now: datetime) -> None:
    row = {
        "id": store.new_id(),
        "job_id": job_id,
        "sequence": store.next_sequence(job_id),
        "type": kind,
        "payload": payload,
        "occurred_at": now,
    }
    store.insert("job_events", row)
    outbox(store, "JobEvent", job_id, event_document(row), now)


def save(store: Store, job: Record, now: datetime, **changes: Any) -> Record:
    changes |= {"revision": job["revision"] + 1, "updated_at": now}
    store.update("jobs", {"id": job["id"], "revision": job["revision"]}, changes)
    return {**job, **changes}


def move(store: Store, job: Record, target: str, now: datetime, **extra: Any) -> Record:
    transition(JOB_TRANSITIONS, job["state"], target)
    moved = save(store, job, now, state=target, **extra)
    payload = {"from": job["state"], "to": target, "progress": float(moved["progress"])}
    event(store, job["id"], "JobStateChanged", payload, now)
    return moved


def settle(store: Store, job: Record, now: datetime) -> Record:
    """Advance progress and, once no unit is open, move the job to its outcome.

    Progress and the final state are written together: progress 1 only exists in a
    terminal state, which the schema also checks.
    """
    if job["state"] in JOB_TERMINAL:
        return job
    states = [unit["state"] for unit in store.units(job["id"])]
    current, result = progress(states), outcome(states, job["cancel_requested"])
    advanced = {"progress": current} if current > float(job["progress"]) else {}
    if result is None:
        return save(store, job, now, **advanced) if advanced else job
    if job["state"] == "queued" and result != "cancelled":
        job = move(store, job, "running", now)
    return move(store, job, result, now, **advanced)


def unit_moved(store: Store, job_id: UUID, unit: Record, target: str, now: datetime) -> None:
    payload = {"unitId": str(unit["id"]), "from": unit["state"], "to": target}
    event(store, job_id, "WorkUnitStateChanged", payload, now)


def offer(store: Store, job: Record, unit: Record, now: datetime, delay: int = 0) -> datetime:
    """Mark a pending unit runnable from `now + delay`; worker-mode jobs also get a TaskReady.

    REQ-WORKER-007: the outbox carries the TaskEnvelope; the dispatcher publishes it once
    `available_at` is reached. Returns the instant from which the unit may run.
    """
    available = now + timedelta(seconds=delay)
    if job["execution_mode"] == "worker":
        envelope = task_envelope(
            task_id=unit["id"],
            job_id=job["id"],
            work_unit_id=unit["id"],
            attempt_id=store.new_id(),
            kind=unit["kind"],
            payload_ref=unit["payload_ref"],
            idempotency_key=f"unit-{unit['id']}-try-{unit['attempts'] + 1}",
            resource_class=unit["resource_class"],
        )
        envelope["not_before"] = available.isoformat()
        # Nothing invalid enters the outbox, so a bad row can never block the dispatcher.
        outbox(store, "TaskReady", job["id"], check_envelope(envelope), now, available_at=available)
    return available


def locked_job(store: Store, job_id: UUID) -> Record:
    row = store.get("jobs", {"id": job_id}, lock=True)
    if row is None:
        raise JobError("job_not_found")
    return row
