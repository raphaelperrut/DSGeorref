"""Commands on an open batch: pause, unpause and per-item cancellation (EPIC-018 Lote 2),
and pause and resume per item (EPIC-067 Lote 3).

Callers hold no lock; each command locks the job first (lock-and-queue policy) and runs
inside the Unit of Work of the idempotent request.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.governor import PRIORITIES
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    ITEM_OPEN,
    JOB_TERMINAL,
    JobError,
)

from . import transitions as tx
from .transitions import Store

Record = dict[str, Any]


def claimable(store: Store, job: Record, unit: Record, now: datetime) -> bool:
    """Worker mode: whether a delivered TaskReady may still start its unit; a paused job
    or item starts nothing (EPIC-018, EPIC-067)."""
    if unit["state"] != "pending" or job["cancel_requested"] or job.get("paused"):
        return False
    if job["state"] not in {"queued", "running"} or job["execution_mode"] != "worker":
        return False
    item = store.get("items", {"id": unit["item_id"]}) if unit.get("item_id") else None
    if item is not None and item.get("paused_at") is not None:
        return False
    return unit["not_before"] is None or unit["not_before"] <= now


def set_priority(store: Store, job_id: UUID, priority: str, actor: UUID) -> Record:
    """EPIC-068: an administrator sets the priority of an open job (decisions 1-3 of #232).

    It orders the queue and multiplies the aging of the job's stages; it never relaxes a
    gate. Setting the priority the job already has is a conflict, like a second pause."""
    if priority not in PRIORITIES:
        raise JobError("invalid_input")
    job = tx.locked_job(store, job_id)
    if job["state"] in JOB_TERMINAL or job["cancel_requested"] or job["priority"] == priority:
        raise JobError("transition_not_allowed")
    now = store.now()
    payload = {"from": job["priority"], "to": priority, "actor": str(actor)}
    job = tx.save(store, job, now, priority=priority)
    tx.event(store, job_id, "JobPriorityChanged", payload, now)
    return job


def pause(store: Store, job_id: UUID) -> Record:
    job = tx.locked_job(store, job_id)
    if job["state"] not in {"queued", "running"} or job["paused"] or job["cancel_requested"]:
        raise JobError("transition_not_allowed")
    now = store.now()
    job = tx.save(store, job, now, paused=True, paused_at=now)
    tx.event(store, job_id, "JobPaused", {"state": job["state"]}, now)
    return job


def unpause(store: Store, job: Record) -> Record:
    now = store.now()
    job = tx.save(store, job, now, paused=False, paused_at=None)
    tx.event(store, job["id"], "JobUnpaused", {"state": job["state"]}, now)
    _offer_again(store, job, store.units(job["id"], lock=True), now)
    return tx.settle(store, job, now)


def _offer_again(store: Store, job: Record, units: list[Record], now: datetime) -> None:
    """Pending work was not offered while paused; offer it now, keeping any backoff."""
    for unit in units:
        if unit["state"] != "pending":
            continue
        wait = unit["not_before"] - now if unit["not_before"] else None
        delay = max(0, int(wait.total_seconds())) if wait else 0
        store.update(
            "work_units",
            {"id": unit["id"], "revision": unit["revision"]},
            {
                "not_before": tx.offer(store, job, unit, now, delay),
                "revision": unit["revision"] + 1,
                "updated_at": now,
            },
        )


def _open_item(store: Store, job_id: UUID, item_id: UUID) -> tuple[Record, Record]:
    job = tx.locked_job(store, job_id)
    item = store.get("items", {"id": item_id, "job_id": job_id}, lock=True)
    if item is None:
        raise JobError("item_not_found")
    if job["state"] in JOB_TERMINAL or item["state"] not in ITEM_OPEN:
        raise JobError("transition_not_allowed")
    if item["cancel_requested_at"] is not None:
        raise JobError("transition_not_allowed")
    return job, item


def pause_item(store: Store, job_id: UUID, item_id: UUID) -> Record:
    """REQ-BEX-007: the item starts nothing new; its running stage finishes. It keeps its
    slot in the admission window, so the batch does not admit another image instead."""
    job, item = _open_item(store, job_id, item_id)
    if item["paused_at"] is not None:
        raise JobError("transition_not_allowed")
    now = store.now()
    _set_pause(store, item, now, now)
    tx.event(store, job_id, "ItemPaused", {"itemId": str(item_id), "key": item["key"]}, now)
    return job


def resume_item(store: Store, job_id: UUID, item_id: UUID) -> Record:
    job, item = _open_item(store, job_id, item_id)
    if item["paused_at"] is None:
        raise JobError("transition_not_allowed")
    now = store.now()
    _set_pause(store, item, None, now)
    tx.event(store, job_id, "ItemResumed", {"itemId": str(item_id), "key": item["key"]}, now)
    units = [u for u in store.units(job_id, lock=True) if u["item_id"] == item_id]
    _offer_again(store, job, units, now)
    return job


def _set_pause(store: Store, item: Record, paused_at: datetime | None, now: datetime) -> None:
    store.update(
        "items",
        {"id": item["id"], "revision": item["revision"]},
        {"paused_at": paused_at, "revision": item["revision"] + 1, "updated_at": now},
    )


def cancel_item(store: Store, job_id: UUID, item_id: UUID) -> Record:
    job, item = _open_item(store, job_id, item_id)
    now = store.now()
    store.update(
        "items",
        {"id": item_id, "revision": item["revision"]},
        {
            "cancel_requested_at": now,
            "paused_at": None,  # a cancelled item is no longer paused (jobs_v9)
            "revision": item["revision"] + 1,
            "updated_at": now,
        },
    )
    for unit in store.units(job_id, lock=True):
        if unit["item_id"] == item_id and unit["state"] in {"pending", "blocked"}:
            tx.unit_moved(store, job_id, unit, "cancelled", now)
            store.update(
                "work_units",
                {"id": unit["id"], "revision": unit["revision"]},
                {"state": "cancelled", "revision": unit["revision"] + 1, "updated_at": now},
            )
    payload = {"itemId": str(item_id), "key": item["key"]}
    tx.event(store, job_id, "ItemCancelRequested", payload, now)
    # The window slot is freed once the item ends; settle admits the next one.
    return tx.settle(store, job, now)
