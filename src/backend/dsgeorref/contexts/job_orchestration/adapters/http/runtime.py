"""Compose the BC-010 REST surface on BC-002 transactions and the jobs schema (EPIC-017)."""

import json
from dataclasses import dataclass
from pathlib import Path

from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_jobs
from dsgeorref.contexts.job_orchestration.application.jobs.service import (
    PlanAuthority,
    unavailable_plans,
)
from dsgeorref.contexts.job_orchestration.application.jobs.surface import JobSurface

from .identity import JobsAccess, JobsAuthorizer

CONTRACTS = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "rest-sse-e-polling-de-reconciliacao-com-contratos-vers"
)
ACCESS, SURFACE = CONTRACTS / "access.json", CONTRACTS / "rest-sse.json"
SUPPORTED = "1.0.0"


@dataclass(frozen=True)
class JobsRuntime:
    tx: IdentityTransactions
    surface: JobSurface
    contract: dict


def build_job_surface(
    tx: IdentityTransactions,
    dsn: str,
    plans: PlanAuthority = unavailable_plans,
    access_path: Path = ACCESS,
    contract_path: Path = SURFACE,
) -> JobsRuntime:
    """Fail closed on an unknown policy or contract. Without a plan authority (#285)
    creating a job is refused; reading, cancelling and resuming existing jobs work."""
    try:
        access = json.loads(access_path.read_text(encoding="utf-8"))
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        if (
            access["version"] != SUPPORTED
            or contract["version"] != SUPPORTED
            or access["administrator_project_bypass"] is not False
            or not access["project_role_grants"]
        ):
            raise ValueError("unsupported jobs access policy or contract")
        governed = IdentityTransactions(
            JobsAccess(tx.access, access), tx.passwords, tx.web, tx.eligibility, tx._replay_key
        )
        surface = JobSurface(build_jobs(dsn, plans), JobsAuthorizer(governed))
        return JobsRuntime(governed, surface, contract)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Denied("internal_error") from error
