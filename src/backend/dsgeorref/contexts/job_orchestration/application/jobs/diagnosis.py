"""EPIC-069 Lote 5: why a job does not progress and what the caller may do about it
(REQ-SMO-004, Owner decision 5 of #233).

Only the job's own stages and its project's quota are shown, never another project. The
safe actions are those the caller's role permits and that apply now; each still runs
through its audited command, and the job's control events are the append-only record.
"""

from collections.abc import Callable, Collection
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol

from dsgeorref.contexts.job_orchestration.domain.jobs.diagnosis import safe_actions
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

Record = dict[str, Any]
CONTROLS = (
    "JobPaused",
    "JobUnpaused",
    "JobCancelRequested",
    "JobPriorityChanged",
    "ItemPaused",
    "ItemResumed",
    "ItemCancelRequested",
)
CONTROLS_SHOWN = 20


class DiagnosisStore(Protocol):
    def now(self) -> datetime: ...
    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None: ...
    def diagnosis_rows(
        self, job_id: Any, now: datetime, controls: list[str], limit: int
    ) -> Record: ...


class JobDiagnosis:
    def __init__(
        self,
        uow: Callable[[], AbstractContextManager[DiagnosisStore]],
        resources: ResourceProfile,
    ) -> None:
        self.uow, self.resources = uow, resources

    def read(self, job_id: Any, permitted: Collection[str]) -> Record:
        """OpenAPI 2.17.0 `JobDiagnosis`, for a caller holding `permitted`."""
        with self.uow() as store:
            job = store.get("jobs", {"id": job_id})
            if job is None:
                raise JobError("job_not_found")
            now = store.now()
            rows = store.diagnosis_rows(job_id, now, list(CONTROLS), CONTROLS_SHOWN)
            quota = store.get("project_quotas", {"project_id": job["project_id"]})
        counts, fairness = rows["counts"], self.resources.fairness
        return {
            "jobId": str(job_id),
            "state": job["state"],
            "priority": job["priority"],
            "agingFactor": fairness.priorities[job["priority"]],
            "paused": job["paused"],
            "cancelRequested": job["cancel_requested"],
            "running": int(counts["running"]),
            "pausedItems": int(counts["paused_items"]),
            "waiting": [
                {
                    "reason": r["reason"],
                    "resourceClass": r["resource_class"],
                    "stages": int(r["stages"]),
                    "oldestWaitSeconds": round(float(r["oldest"]), 1),
                }
                for r in rows["waiting"]
            ],
            "quota": {
                "share": None if quota is None or quota["share"] is None else float(quota["share"]),
                "maxStages": None if quota is None else quota["max_stages"],
                "globalShare": fairness.project_share,
            },
            "actions": safe_actions(job, int(counts["failed"]), permitted),
            "audit": [
                {
                    "sequence": r["sequence"],
                    "type": r["type"],
                    "occurredAt": r["occurred_at"].isoformat(),
                }
                for r in rows["controls"]
            ],
        }
