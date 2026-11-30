"""Compose the BC-010 REST surface on BC-002 transactions and the jobs schema (EPIC-017)."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dsgeorref.contexts.identity_access.application.local_identity.transactions import (
    IdentityTransactions,
)
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.jobs.bundling import build_bundle_source
from dsgeorref.contexts.job_orchestration.adapters.jobs.observing import (
    build_diagnosis,
    build_metrics,
    build_progress,
    build_slos,
)
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_governor_state,
    build_jobs,
    build_quotas,
)
from dsgeorref.contexts.job_orchestration.application.jobs.admin import AdminSurface
from dsgeorref.contexts.job_orchestration.application.jobs.service import (
    PlanAuthority,
    unavailable_plans,
)
from dsgeorref.contexts.job_orchestration.application.jobs.stream import StreamProfile
from dsgeorref.contexts.job_orchestration.application.jobs.surface import JobSurface
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

from .identity import JobsAccess, JobsAuthorizer

CONTRACTS = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "rest-sse-e-polling-de-reconciliacao-com-contratos-vers"
)
ACCESS, SURFACE = CONTRACTS / "access.json", CONTRACTS / "rest-sse.json"
ACCESS_SUPPORTED, SURFACE_SUPPORTED = "1.10.0", "1.15.0"


@dataclass(frozen=True)
class JobsRuntime:
    tx: IdentityTransactions
    surface: JobSurface
    contract: dict[str, Any]
    profile: StreamProfile
    admin: AdminSurface


def build_job_surface(
    tx: IdentityTransactions,
    dsn: str,
    plans: PlanAuthority = unavailable_plans,
    access_path: Path | None = None,
    contract_path: Path | None = None,
) -> JobsRuntime:
    """Fail closed on an unknown policy or contract. Without a plan authority (#285)
    creating a job is refused; reading, cancelling and resuming existing jobs work."""
    try:
        access = json.loads((access_path or ACCESS).read_text(encoding="utf-8"))
        contract = json.loads((contract_path or SURFACE).read_text(encoding="utf-8"))
        if (
            access["version"] != ACCESS_SUPPORTED
            or contract["version"] != SURFACE_SUPPORTED
            or access["administrator_project_bypass"] is not False
            or not access["project_role_grants"]
        ):
            raise ValueError("unsupported jobs access policy or contract")
        governed = IdentityTransactions(
            JobsAccess(tx.access, access), tx.passwords, tx.web, tx.eligibility, tx._replay_key
        )
        authorizer, state = JobsAuthorizer(governed), build_governor_state(dsn)
        jobs, progress = build_jobs(dsn, plans), build_progress(dsn).read
        surface = JobSurface(jobs, authorizer, progress, build_diagnosis(dsn).read)
        metrics = build_metrics(dsn).read
        slos = build_slos(dsn).read
        bundle = build_bundle_source(dsn)
        admin = AdminSurface(authorizer, state, build_quotas(dsn), metrics, slos, bundle)
        stream = StreamProfile.load(contract["sse"])
        return JobsRuntime(governed, surface, contract, stream, admin)
    except (OSError, ValueError, TypeError, KeyError, JobError) as error:
        raise Denied("internal_error") from error
