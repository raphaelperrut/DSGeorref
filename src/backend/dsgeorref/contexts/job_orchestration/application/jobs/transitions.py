"""Shared job mutations inside one transaction: state, progress, events, outbox, readiness.

Callers hold the job row lock (FOR UPDATE) before using these helpers, so the event
sequence and the derived outcome are computed against a stable job.
"""

from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.batch import item_state
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    ITEM_OPEN,
    ITEM_TRANSITIONS,
    JOB_TERMINAL,
    JOB_TRANSITIONS,
    UNIT_TRANSITIONS,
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
    def items(self, job_id: UUID) -> list[Record]: ...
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


def refresh(store: Store, job: Record, now: datetime) -> list[tuple[str, list[str]]]:
    """Derive every item of the job from its stages; write and announce those that moved.

    Returns (item state, unit states) per item, for the outcome and the progress.
    Items change only here, under the job lock, so they never disagree with their units.
    """
    stages: dict[Any, list[Record]] = {}
    for unit in store.units(job["id"]):
        stages.setdefault(unit["item_id"], []).append(unit)
    derived = []
    for item in store.items(job["id"]):
        units = sorted(stages.get(item["id"], []), key=lambda unit: unit["stage"])
        state = item_state(units, admitted=item["admitted_at"] is not None)
        if state != item["state"]:
            _move_item(store, job, item, units, state, now)
        derived.append((state, [unit["state"] for unit in units]))
    return derived


def _move_item(
    store: Store, job: Record, item: Record, units: list[Record], target: str, now: datetime
) -> None:
    transition(ITEM_TRANSITIONS, item["state"], target)
    broken = next((u for u in units if u["state"] in {"failed", "quarantined"}), None)
    changes: Record = {
        "state": target,
        "failure_code": broken["failure_code"] if target == "failed" and broken else None,
        "revision": item["revision"] + 1,
        "updated_at": now,
    }
    if target not in ITEM_OPEN:
        changes["paused_at"] = None  # a closed item is no longer paused (jobs_v9)
    if target == "succeeded":
        # The item publishes what its last stage published (REQ-EPIC-062).
        changes["result_ref"] = units[-1]["result_ref"]
    store.update("items", {"id": item["id"], "revision": item["revision"]}, changes)
    payload = {"itemId": str(item["id"]), "key": item["key"], "from": item["state"], "to": target}
    event(store, job["id"], "ItemStateChanged", payload, now)


def settle(store: Store, job: Record, now: datetime) -> Record:
    """Advance progress and, once no item is open, move the job to its outcome.

    Progress and the final state are written together: progress 1 only exists in a
    terminal state, which the schema also checks.
    """
    if job["state"] in JOB_TERMINAL:
        return job
    items = refresh(store, job, now)
    admit(store, job, now)
    current = progress(items)
    result = outcome([state for state, _units in items], job["cancel_requested"])
    advanced: Record = {"progress": current} if current > float(job["progress"]) else {}
    if result is None:
        return save(store, job, now, **advanced) if advanced else job
    if job["state"] == "queued" and result != "cancelled":
        job = move(store, job, "running", now)
    if job.get("paused"):
        # A job that ended is no longer paused: a later resume must find it runnable.
        advanced |= {"paused": False, "paused_at": None}
    return move(store, job, result, now, **advanced)


def admit(store: Store, job: Record, now: datetime) -> int:
    """Fill the admission window with waiting items, in plan order (REQ-BEX-002/008).

    Returns how many items entered. A paused or cancelled job admits nothing.
    """
    if job["cancel_requested"] or job.get("paused") or job["state"] in JOB_TERMINAL:
        return 0
    items = store.items(job["id"])
    admitted = [i for i in items if i["admitted_at"] is not None]
    busy = sum(item["state"] in ITEM_OPEN for item in admitted)
    waiting = [i for i in items if i["admitted_at"] is None and i["state"] == "pending"]
    entering = waiting[: max(0, int(job["items_in_flight"]) - busy)]
    for item in entering:
        store.update(
            "items",
            {"id": item["id"], "revision": item["revision"]},
            {"admitted_at": now, "revision": item["revision"] + 1, "updated_at": now},
        )
        first = store.get("work_units", {"item_id": item["id"], "stage": 0}, lock=True)
        if first is None:
            raise JobError("authority_unavailable")
        release(store, job, first, now)
        payload = {"itemId": str(item["id"]), "key": item["key"]}
        event(store, job["id"], "ItemAdmitted", payload, now)
    return len(entering)


def release(store: Store, job: Record, unit: Record, now: datetime) -> None:
    """A blocked stage becomes runnable: its item was admitted or the stage before succeeded."""
    transition(UNIT_TRANSITIONS, unit["state"], "pending")
    store.update(
        "work_units",
        {"id": unit["id"], "revision": unit["revision"]},
        {
            "state": "pending",
            "not_before": offer(store, job, {**unit, "state": "pending"}, now),
            "revision": unit["revision"] + 1,
            "updated_at": now,
        },
    )
    unit_moved(store, job["id"], unit, "pending", now)


def stop_requested(store: Store, job: Record, unit: Record) -> bool:
    """Running work must stop: its job or its item asked for cancellation."""
    if job["cancel_requested"]:
        return True
    item = store.get("items", {"id": unit["item_id"]})
    return item is not None and item["cancel_requested_at"] is not None


def start_item(store: Store, job: Record, unit: Record, now: datetime) -> None:
    """The first acquisition of a stage starts its item (no full refresh on the hot path)."""
    item = store.get("items", {"id": unit["item_id"]}, lock=True)
    if item is not None and item["state"] == "pending":
        _move_item(store, job, item, [], "running", now)


def unit_moved(
    store: Store,
    job_id: UUID,
    unit: Record,
    target: str,
    now: datetime,
    attempt: tuple[UUID, int] | None = None,
) -> None:
    """A move into or out of running names its attempt (EPIC-069 correlation)."""
    payload: Record = {"unitId": str(unit["id"]), "from": unit["state"], "to": target}
    if attempt is not None:
        payload |= {"attemptId": str(attempt[0]), "attempt": attempt[1]}
    event(store, job_id, "WorkUnitStateChanged", payload, now)


def offer(store: Store, job: Record, unit: Record, now: datetime, delay: int = 0) -> datetime:
    """Mark a pending unit runnable from `now + delay`; worker-mode jobs also get a TaskReady.

    REQ-WORKER-007: the outbox carries the TaskEnvelope; the dispatcher publishes it once
    `available_at` is reached. Returns the instant from which the unit may run.
    """
    available = now + timedelta(seconds=delay)
    # A paused job or item offers nothing; resuming offers its pending units again
    # (EPIC-018, EPIC-067).
    item = store.get("items", {"id": unit["item_id"]}) if unit.get("item_id") else None
    item_paused = item is not None and item.get("paused_at") is not None
    if job["execution_mode"] == "worker" and not job.get("paused") and not item_paused:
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
