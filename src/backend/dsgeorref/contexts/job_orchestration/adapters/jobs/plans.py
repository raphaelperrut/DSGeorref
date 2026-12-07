"""The ProcessingPlan authority of the jobs (EPIC-029 Lote 4, #285).

BC-004 publishes the ExecutionPlanSnapshot of a stored plan (Published Language: plan id,
version and, per image, one unit per stage with its kind, payload reference and resource
class). This anti-corruption layer turns it into the BC-010 `Plan`; a plan of another
project, or unknown, is None, and a malformed snapshot is refused by the job model. When
BC-004 cannot answer, creating the job fails closed (`plan_authority_unavailable`).
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.application.jobs.service import PlanAuthority
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec

Snapshots = Callable[[UUID, UUID], dict[str, Any] | None]


def snapshot_authority(snapshots: Snapshots) -> PlanAuthority:
    def plans(project: UUID, plan_id: UUID) -> Plan | None:
        try:
            snapshot = snapshots(project, plan_id)
        except Exception as error:  # BC-004 unreachable or its plan unreadable: fail closed
            raise JobError("plan_authority_unavailable") from error
        if snapshot is None:
            return None
        try:
            units = tuple(UnitSpec(**unit) for unit in snapshot["units"])
            return Plan(UUID(snapshot["plan_id"]), str(snapshot["version"]), units)
        except (KeyError, TypeError, ValueError) as error:
            raise JobError("invalid_input") from error

    return plans
