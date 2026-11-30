"""EPIC-069 Lote 5: the safe actions a diagnosis offers (REQ-SMO-004, Owner decision 5).

An action is offered only if the caller may run it (BC-002 decides, without auditing a
check that is not a request) and only if it applies to the job as it is now. Running it
still goes through the audited command of its operation.
"""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any

from .model import JOB_TERMINAL

Record = Mapping[str, Any]


def _open(job: Record) -> bool:
    return job["state"] not in JOB_TERMINAL and not job["cancel_requested"]


@dataclass(frozen=True)
class Action:
    name: str
    permission: str
    operation: str
    applies: Callable[[Record, int], bool]  # (job, failed work units) -> offered now?


ACTIONS = (
    Action(
        "pause",
        "job:pause",
        "post_jobs_jobid_pause",
        lambda job, _failed: job["state"] == "running" and _open(job) and not job["paused"],
    ),
    Action(
        "resume",
        "job:resume",
        "post_jobs_jobid_resume",
        lambda job, failed: (
            (_open(job) and job["paused"]) or (job["state"] in {"partial", "failed"} and failed > 0)
        ),
    ),
    Action(
        "cancel",
        "job:cancel",
        "post_jobs_jobid_cancel",
        lambda job, _failed: _open(job),
    ),
    Action(
        "priority",
        "job_priority:update",
        "post_jobs_jobid_priority",
        lambda job, _failed: _open(job),
    ),
    Action(
        "quota",
        "project_quota:update",
        "put_admin_projects_projectid_quota",
        lambda _job, _failed: True,
    ),
)
PERMISSIONS = tuple(sorted({action.permission for action in ACTIONS}))
INSTANCE = frozenset({"job_priority:update", "project_quota:update"})


def safe_actions(job: Record, failed: int, permitted: Collection[str]) -> list[dict[str, str]]:
    """The actions the caller may run on this job now, in a fixed order."""
    return [
        {"action": action.name, "operationId": action.operation}
        for action in ACTIONS
        if action.permission in permitted and action.applies(job, failed)
    ]
