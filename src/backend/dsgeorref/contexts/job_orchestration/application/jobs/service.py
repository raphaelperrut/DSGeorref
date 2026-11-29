"""BC-010 job use cases on an explicit Unit of Work (EPIC-014; REQ-DBSCHEMA-008/009, REQ-EPIC-014).

Authorization is decided by the transport composition (REST in EPIC-017) through
BC-002 before each call; these services receive the authorized actor. Every change
appends a job event and an outbox row in the same transaction.
"""

import hashlib
import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from dsgeorref.contexts.job_orchestration.domain.jobs.batch import BatchProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    EXECUTION_MODES,
    JOB_TERMINAL,
    JobError,
    Plan,
    progress,
)

from . import control
from . import transitions as tx
from .transitions import event_document

__all__ = ["Jobs", "event_document", "item_view", "job_view", "unavailable_plans"]

Record = dict[str, Any]
MAX_PAGE = 200
MIN_KEY, MAX_KEY = 16, 128
# A concurrent request with the same key may commit first; each round re-reads it.
ATTEMPTS = 3


class JobStore(Protocol):
    def now(self) -> datetime: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def insert(self, table: str, record: Record) -> None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...
    def units(self, job_id: UUID, *, lock: bool = False) -> list[Record]: ...
    def items(self, job_id: UUID) -> list[Record]: ...
    def next_sequence(self, job_id: UUID) -> int: ...
    def events(self, job_id: UUID, after: int, limit: int) -> list[Record]: ...
    def item_page(self, job_id: UUID, start: int, limit: int) -> list[Record]: ...


UnitOfWork = Callable[[], AbstractContextManager[JobStore]]
# Resolves a project's plan; None if unknown. Raises plan_authority_unavailable when absent.
PlanAuthority = Callable[[UUID, UUID], Plan | None]


def unavailable_plans(_project: UUID, _plan: UUID) -> Plan | None:
    """Fail-closed default until EPIC-029 composes the ProcessingPlan authority."""
    raise JobError("plan_authority_unavailable")


def event_view(row: Record) -> dict[str, Any]:
    """OpenAPI `JobEvent`."""
    return {
        "eventId": str(row["id"]),
        "jobId": str(row["job_id"]),
        "sequence": row["sequence"],
        "type": row["type"],
        "occurredAt": row["occurred_at"].isoformat(),
        "payload": row["payload"],
    }


def job_view(row: Record) -> dict[str, Any]:
    """OpenAPI 2.6.0 `Job`."""
    return {
        "jobId": str(row["id"]),
        "projectId": str(row["project_id"]),
        "planId": str(row["plan_id"]),
        "state": row["state"],
        "progress": float(row["progress"]),
        "revision": row["revision"],
        "createdAt": row["created_at"].isoformat(),
        "updatedAt": row["updated_at"].isoformat(),
        "paused": bool(row.get("paused", False)),
    }


def item_view(row: Record) -> dict[str, Any]:
    """OpenAPI 2.9.0 `JobItem`: one image of the batch and its verdict (EPIC-018); waitReason
    is why its next stage waits for the Resource Governor, if it does (EPIC-019)."""
    return {
        "itemId": str(row["id"]),
        "key": row["key"],
        "position": row["position"],
        "state": row["state"],
        "admitted": row["admitted_at"] is not None,
        "cancelRequested": row["cancel_requested_at"] is not None,
        "failureCode": row["failure_code"],
        "resultRef": row["result_ref"],
        "stages": int(row["stages"]),
        "stagesSucceeded": int(row["stages_succeeded"]),
        "waitReason": row.get("wait_reason"),
        "updatedAt": row["updated_at"].isoformat(),
    }


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _key(key: Any) -> str:
    if not isinstance(key, str) or not MIN_KEY <= len(key) <= MAX_KEY or not key.strip():
        raise JobError("invalid_input")
    return key


class Jobs:
    def __init__(
        self,
        uow: UnitOfWork,
        plans: PlanAuthority = unavailable_plans,
        batch: BatchProfile | None = None,
    ) -> None:
        self.uow, self.plans, self.batch = uow, plans, batch or BatchProfile()

    # Commands ---------------------------------------------------------------------------

    def create(
        self, actor: UUID, project: UUID, key: str, plan_id: UUID, execution_mode: str = "worker"
    ) -> Record:
        if execution_mode not in EXECUTION_MODES:
            raise JobError("invalid_input")
        request = {"project": str(project), "plan": str(plan_id), "mode": execution_mode}
        return self._idempotent(
            "post_projects_projectid_jobs",
            actor,
            _key(key),
            request,
            lambda store: self._create(store, actor, project, plan_id, execution_mode),
        )

    def request_cancel(self, actor: UUID, job_id: UUID, key: str) -> Record:
        request = {"job": str(job_id)}
        return self._idempotent(
            "post_jobs_jobid_cancel",
            actor,
            _key(key),
            request,
            lambda store: self._cancel(store, job_id),
        )

    def resume(self, actor: UUID, job_id: UUID, key: str) -> Record:
        """Lift a pause, or reopen the failed work of a partial or failed job."""
        request = {"job": str(job_id)}
        return self._idempotent(
            "post_jobs_jobid_resume", actor, _key(key), request, lambda s: self._resume(s, job_id)
        )

    def pause(self, actor: UUID, job_id: UUID, key: str) -> Record:
        """EPIC-018: admit and start nothing new; running stages finish (decision 4)."""
        request = {"job": str(job_id)}
        return self._idempotent(
            "post_jobs_jobid_pause", actor, _key(key), request, lambda s: control.pause(s, job_id)
        )

    def cancel_item(self, actor: UUID, job_id: UUID, item_id: UUID, key: str) -> Record:
        """EPIC-018: cancel one image; the rest of the batch goes on (REQ-BEX-007)."""
        request = {"job": str(job_id), "item": str(item_id)}
        return self._idempotent(
            "post_jobs_jobid_items_itemid_cancel",
            actor,
            _key(key),
            request,
            lambda s: control.cancel_item(s, job_id, item_id),
        )

    # Queries ----------------------------------------------------------------------------

    def get(self, job_id: UUID) -> Record:
        with self.uow() as store:
            return self._job(store, job_id)

    def events(self, job_id: UUID, after: int, limit: int) -> list[Record]:
        return self.page(job_id, after, limit)[1]

    def page(self, job_id: UUID, after: int, limit: int) -> tuple[str, list[Record]]:
        """The job state, then its events after `after`, in one transaction (EPIC-017).

        The state is read first: once it is terminal every event of the job is
        committed, so the page that follows holds all that is left."""
        if type(after) is not int or after < 0 or type(limit) is not int:
            raise JobError("invalid_input")
        if not 1 <= limit <= MAX_PAGE:
            raise JobError("invalid_input")
        with self.uow() as store:
            state = self._job(store, job_id)["state"]
            return state, store.events(job_id, after, limit)

    def items(self, job_id: UUID, start: int, limit: int) -> tuple[list[Record], int | None]:
        """The images from position `start`, and the position of the next page (or None)."""
        if type(start) is not int or start < 0 or type(limit) is not int:
            raise JobError("invalid_input")
        if not 1 <= limit <= MAX_PAGE:
            raise JobError("invalid_input")
        with self.uow() as store:
            self._job(store, job_id)
            rows = store.item_page(job_id, start, limit + 1)
        following = rows[limit]["position"] if len(rows) > limit else None
        return rows[:limit], following

    def item(self, job_id: UUID, item_id: UUID) -> Record:
        with self.uow() as store:
            row = store.get("items", {"id": item_id, "job_id": job_id})
        if row is None:
            raise JobError("item_not_found")
        return row

    def units(self, job_id: UUID) -> list[Record]:
        with self.uow() as store:
            self._job(store, job_id)
            return store.units(job_id)

    # Internals --------------------------------------------------------------------------

    def _idempotent(
        self,
        operation: str,
        actor: UUID,
        key: str,
        request: Record,
        action: Callable[[JobStore], Record],
    ) -> Record:
        payload_hash = _digest(json.dumps(request, sort_keys=True))
        identity = {"operation": operation, "principal_id": actor, "key_hash": _digest(key)}
        for _attempt in range(ATTEMPTS):
            try:
                with self.uow() as store:
                    earlier = store.get("requests", identity)
                    if earlier is not None:
                        if earlier["payload_hash"] != payload_hash:
                            raise JobError("duplicate")
                        return self._job(store, earlier["outcome_id"])
                    row = action(store)
                    store.insert(
                        "requests",
                        {
                            **identity,
                            "payload_hash": payload_hash,
                            "outcome_id": row["id"],
                            "created_at": store.now(),
                        },
                    )
                    return row
            except JobError:
                # A concurrent twin may have committed the same key while this attempt ran:
                # its insert collides (duplicate), or its effect makes this one invalid
                # (a second resume of the same job). Replay its outcome next round
                # (REQ-RUN-007); without such a twin the error stands.
                if self._replayable(identity, payload_hash) is None:
                    raise
        raise JobError("duplicate")

    def _replayable(self, identity: Record, payload_hash: str) -> Record | None:
        with self.uow() as store:
            earlier = store.get("requests", identity)
        return earlier if earlier is not None and earlier["payload_hash"] == payload_hash else None

    def _create(
        self, store: JobStore, actor: UUID, project: UUID, plan_id: UUID, mode: str
    ) -> Record:
        plan = self.plans(project, plan_id)
        if plan is None or plan.plan_id != plan_id:
            raise JobError("plan_not_found")
        now, job_id = store.now(), store.new_id()
        row = {
            "id": job_id,
            "project_id": project,
            "plan_id": plan_id,
            "plan_version": plan.version,
            "execution_mode": mode,
            "state": "queued",
            "cancel_requested": False,
            "progress": 0,
            "items_in_flight": self.batch.items_in_flight,
            "revision": 1,
            "created_by": actor,
            "created_at": now,
            "updated_at": now,
        }
        store.insert("jobs", row)
        self._insert_items(store, row, plan, now)
        payload = {
            "state": "queued",
            "planVersion": plan.version,
            "items": len(plan.items()),
            "units": len(plan.units),
        }
        tx.event(store, job_id, "JobCreated", payload, now)
        return row

    @staticmethod
    def _insert_items(store: JobStore, row: Record, plan: Plan, now: datetime) -> None:
        """One item per image, its stages in plan order (EPIC-018).

        The first `items_in_flight` items are admitted and their stage 0 offered; the
        others wait with every stage blocked until an admitted item ends.
        """
        job_id = row["id"]
        window = int(row["items_in_flight"])
        position = 0
        for index, (key, stages) in enumerate(plan.items()):
            item_id = store.new_id()
            store.insert(
                "items",
                {
                    "id": item_id,
                    "job_id": job_id,
                    "position": index,
                    "key": key,
                    "state": "pending",
                    "admitted_at": now if index < window else None,
                    "revision": 1,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            for stage, spec in enumerate(stages):
                unit = {
                    "id": store.new_id(),
                    "job_id": job_id,
                    "item_id": item_id,
                    "stage": stage,
                    "position": position,
                    "kind": spec.kind,
                    "payload_ref": spec.payload_ref,
                    "resource_class": spec.resource_class,
                    # Only the first stage of an admitted item is runnable.
                    "state": "pending" if stage == 0 and index < window else "blocked",
                    "attempts": 0,
                    "revision": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                if unit["state"] == "pending":
                    unit["not_before"] = tx.offer(store, row, unit, now)
                store.insert("work_units", unit)
                position += 1

    def _cancel(self, store: JobStore, job_id: UUID) -> Record:
        job = tx.locked_job(store, job_id)
        if job["state"] in JOB_TERMINAL:
            raise JobError("transition_not_allowed")
        now = store.now()
        for unit in store.units(job_id, lock=True):
            if unit["state"] in {"pending", "blocked"}:
                # Pending and blocked work never started, so it is cancelled now;
                # running work stops at its next safe point (REQ-WORKER-009).
                store.update(
                    "work_units",
                    {"id": unit["id"], "revision": unit["revision"]},
                    {"state": "cancelled", "revision": unit["revision"] + 1, "updated_at": now},
                )
        # A cancelled job is no longer paused: what still runs stops at its safe point.
        unpause = {"paused": False, "paused_at": None} if job.get("paused") else {}
        job = tx.save(store, job, now, cancel_requested=True, cancel_requested_at=now, **unpause)
        tx.event(store, job_id, "JobCancelRequested", {"state": job["state"]}, now)
        if job["state"] == "running":
            job = tx.move(store, job, "cancelling", now)
        return tx.settle(store, job, now)

    def _resume(self, store: JobStore, job_id: UUID) -> Record:
        job = tx.locked_job(store, job_id)
        if job["paused"]:
            return control.unpause(store, job)
        failed = [u for u in store.units(job_id, lock=True) if u["state"] == "failed"]
        if job["state"] not in {"partial", "failed"} or not failed:
            raise JobError("transition_not_allowed")
        now = store.now()
        for unit in failed:
            store.update(
                "work_units",
                {"id": unit["id"], "revision": unit["revision"]},
                {
                    "state": "pending",
                    "failure_code": None,
                    # A resume starts a new run with a fresh retry budget (REQ-EPIC-016).
                    "retry_base": unit["attempts"],
                    "not_before": tx.offer(store, job, unit, now),
                    "revision": unit["revision"] + 1,
                    "updated_at": now,
                },
            )
        items = tx.refresh(store, job, now)
        return tx.move(store, job, "queued", now, progress=progress(items))

    def _job(self, store: JobStore, job_id: UUID, *, lock: bool = False) -> Record:
        row = store.get("jobs", {"id": job_id}, lock=lock)
        if row is None:
            raise JobError("job_not_found")
        return row
