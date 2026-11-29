"""What the stage supervisor reads from and records in PostgreSQL (EPIC-067 Lote 2).

Neither call is fenced by the lease: the reservation is read once, before the stage
starts, and an event about a killed or orphaned stage must be recorded even when its
lease is already lost or its worker is gone.
"""

from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

from . import transitions as tx
from .engine import Engine, Lease


def reserved_memory(engine: Engine, lease: Lease) -> int | None:
    """The memory the governor reserved for this attempt (decision 6), if it reserved any."""
    with engine.uow() as store:
        row = store.get("attempts", {"id": lease.attempt_id})
    value = None if row is None else row.get("reserved_memory_bytes")
    return int(value) if value else None


def record(engine: Engine, job_id: Any, kind: str, payload: dict[str, Any]) -> bool:
    """Append a job event; False when the job no longer exists."""
    job = UUID(str(job_id))
    with engine.uow() as store:
        try:
            tx.locked_job(store, job)
        except JobError:
            return False
        tx.event(store, job, kind, payload, store.now())
    return True
