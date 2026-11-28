"""EPIC-018 Lote 2 commands on an open batch: pause, unpause and per-item cancellation.

Callers hold no lock; each command locks the job first (lock-and-queue policy) and runs
inside the Unit of Work of the idempotent request.
"""

from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    ITEM_OPEN,
    JOB_TERMINAL,
    JobError,
)

from . import transitions as tx
from .transitions import Store

Record = dict[str, Any]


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
    # Pending work was not offered while paused; offer it now, keeping any backoff.
    for unit in store.units(job["id"], lock=True):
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
    return tx.settle(store, job, now)


def cancel_item(store: Store, job_id: UUID, item_id: UUID) -> Record:
    job = tx.locked_job(store, job_id)
    item = store.get("items", {"id": item_id, "job_id": job_id}, lock=True)
    if item is None:
        raise JobError("item_not_found")
    if job["state"] in JOB_TERMINAL or item["state"] not in ITEM_OPEN:
        raise JobError("transition_not_allowed")
    if item["cancel_requested_at"] is not None:
        raise JobError("transition_not_allowed")
    now = store.now()
    store.update(
        "items",
        {"id": item_id, "revision": item["revision"]},
        {"cancel_requested_at": now, "revision": item["revision"] + 1, "updated_at": now},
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
