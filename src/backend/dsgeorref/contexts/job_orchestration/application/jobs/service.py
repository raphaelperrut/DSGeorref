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

from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    EXECUTION_MODES,
    JOB_TERMINAL,
    JOB_TRANSITIONS,
    UNIT_TRANSITIONS,
    JobError,
    Plan,
    outcome,
    progress,
    transition,
)

Record = dict[str, Any]
MAX_PAGE = 200
MIN_KEY, MAX_KEY = 16, 128
EVENT_VERSION = "1.0.0"
# A concurrent request with the same key may commit first; each round re-reads it.
ATTEMPTS = 3


class JobStore(Protocol):
    def now(self) -> datetime: ...
    def new_id(self) -> UUID: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def insert(self, table: str, record: Record) -> None: ...
    def update(self, table: str, key: Record, changes: Record) -> None: ...
    def units(self, job_id: UUID, *, lock: bool = False) -> list[Record]: ...
    def next_sequence(self, job_id: UUID) -> int: ...
    def events(self, job_id: UUID, after: int, limit: int) -> list[Record]: ...


UnitOfWork = Callable[[], AbstractContextManager[JobStore]]
# Resolves a project's plan; None if unknown. Raises plan_authority_unavailable when absent.
PlanAuthority = Callable[[UUID, UUID], Plan | None]


def unavailable_plans(_project: UUID, _plan: UUID) -> Plan | None:
    """Fail-closed default until EPIC-029 composes the ProcessingPlan authority."""
    raise JobError("plan_authority_unavailable")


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
    }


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


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _key(key: Any) -> str:
    if not isinstance(key, str) or not MIN_KEY <= len(key) <= MAX_KEY or not key.strip():
        raise JobError("invalid_input")
    return key


class Jobs:
    def __init__(self, uow: UnitOfWork, plans: PlanAuthority = unavailable_plans) -> None:
        self.uow, self.plans = uow, plans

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
        request = {"job": str(job_id)}
        return self._idempotent(
            "post_jobs_jobid_resume", actor, _key(key), request, lambda s: self._resume(s, job_id)
        )

    def record_unit(
        self, job_id: UUID, unit_id: UUID, target: str, failure_code: str | None = None
    ) -> Record:
        """Engine-facing: move one work unit and derive the job's state, progress and outcome."""
        with self.uow() as store:
            job = self._job(store, job_id, lock=True)
            unit = store.get("work_units", {"id": unit_id, "job_id": job_id}, lock=True)
            if unit is None:
                raise JobError("job_not_found")
            transition(UNIT_TRANSITIONS, unit["state"], target)
            now = store.now()
            store.update(
                "work_units",
                {"id": unit_id, "revision": unit["revision"]},
                {
                    "state": target,
                    "attempts": unit["attempts"] + (target == "running"),
                    "failure_code": failure_code if target in {"failed", "quarantined"} else None,
                    "revision": unit["revision"] + 1,
                    "updated_at": now,
                },
            )
            payload = {"unitId": str(unit_id), "from": unit["state"], "to": target}
            self._event(store, job_id, "WorkUnitStateChanged", payload, now)
            if target == "running" and job["state"] == "queued":
                job = self._move(store, job, "running", now)
            return self._settle(store, job, now)

    # Queries ----------------------------------------------------------------------------

    def get(self, job_id: UUID) -> Record:
        with self.uow() as store:
            return self._job(store, job_id)

    def events(self, job_id: UUID, after: int, limit: int) -> list[Record]:
        if type(after) is not int or after < 0 or type(limit) is not int:
            raise JobError("invalid_input")
        if not 1 <= limit <= MAX_PAGE:
            raise JobError("invalid_input")
        with self.uow() as store:
            self._job(store, job_id)
            return store.events(job_id, after, limit)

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
            except JobError as error:
                # A concurrent twin committed the same key: replay its outcome next round.
                if error.code != "duplicate" or self._replayable(identity, payload_hash) is None:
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
            "revision": 1,
            "created_by": actor,
            "created_at": now,
            "updated_at": now,
        }
        store.insert("jobs", row)
        for position, spec in enumerate(plan.units):
            store.insert(
                "work_units",
                {
                    "id": store.new_id(),
                    "job_id": job_id,
                    "position": position,
                    "kind": spec.kind,
                    "payload_ref": spec.payload_ref,
                    "resource_class": spec.resource_class,
                    "state": "pending",
                    "attempts": 0,
                    "revision": 1,
                    "created_at": now,
                    "updated_at": now,
                },
            )
        payload = {"state": "queued", "planVersion": plan.version, "units": len(plan.units)}
        self._event(store, job_id, "JobCreated", payload, now)
        return row

    def _cancel(self, store: JobStore, job_id: UUID) -> Record:
        job = self._job(store, job_id, lock=True)
        if job["state"] in JOB_TERMINAL:
            raise JobError("transition_not_allowed")
        now = store.now()
        for unit in store.units(job_id, lock=True):
            if unit["state"] == "pending":
                # Pending work never started, so it is cancelled now;
                # running work stops at its next safe point.
                store.update(
                    "work_units",
                    {"id": unit["id"], "revision": unit["revision"]},
                    {"state": "cancelled", "revision": unit["revision"] + 1, "updated_at": now},
                )
        job = self._save(store, job, now, cancel_requested=True)
        self._event(store, job_id, "JobCancelRequested", {"state": job["state"]}, now)
        if job["state"] == "running":
            job = self._move(store, job, "cancelling", now)
        return self._settle(store, job, now)

    def _resume(self, store: JobStore, job_id: UUID) -> Record:
        job = self._job(store, job_id, lock=True)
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
                    "revision": unit["revision"] + 1,
                    "updated_at": now,
                },
            )
        states = [u["state"] for u in store.units(job_id)]
        return self._move(store, job, "queued", now, progress=progress(states))

    def _settle(self, store: JobStore, job: Record, now: datetime) -> Record:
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
            return self._save(store, job, now, **advanced) if advanced else job
        if job["state"] == "queued" and result != "cancelled":
            job = self._move(store, job, "running", now)
        return self._move(store, job, result, now, **advanced)

    def _move(
        self, store: JobStore, job: Record, target: str, now: datetime, **extra: Any
    ) -> Record:
        transition(JOB_TRANSITIONS, job["state"], target)
        moved = self._save(store, job, now, state=target, **extra)
        payload = {"from": job["state"], "to": target, "progress": float(moved["progress"])}
        self._event(store, job["id"], "JobStateChanged", payload, now)
        return moved

    def _save(self, store: JobStore, job: Record, now: datetime, **changes: Any) -> Record:
        changes |= {"revision": job["revision"] + 1, "updated_at": now}
        store.update("jobs", {"id": job["id"], "revision": job["revision"]}, changes)
        return {**job, **changes}

    def _event(
        self, store: JobStore, job_id: UUID, kind: str, payload: Record, now: datetime
    ) -> None:
        event = {
            "id": store.new_id(),
            "job_id": job_id,
            "sequence": store.next_sequence(job_id),
            "type": kind,
            "payload": payload,
            "occurred_at": now,
        }
        store.insert("job_events", event)
        store.insert(
            "outbox",
            {
                "id": store.new_id(),
                "kind": "JobEvent",
                "aggregate_id": job_id,
                "payload": event_document(event),
                "payload_version": EVENT_VERSION,
                "created_at": now,
                "published_at": None,
            },
        )

    def _job(self, store: JobStore, job_id: UUID, *, lock: bool = False) -> Record:
        row = store.get("jobs", {"id": job_id}, lock=lock)
        if row is None:
            raise JobError("job_not_found")
        return row
