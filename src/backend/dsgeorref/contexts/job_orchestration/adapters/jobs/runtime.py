"""Compose BC-010 job services on PostgreSQL; the plan authority fails closed by default."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.application.jobs.dispatch import Dispatcher, Publish
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Handler, Runner
from dsgeorref.contexts.job_orchestration.application.jobs.service import (
    Jobs,
    PlanAuthority,
    unavailable_plans,
)
from dsgeorref.contexts.job_orchestration.application.jobs.worker import (
    DrainAuthority,
    DrainReconciler,
    Worker,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.batch import BatchProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JobError,
    RetryPolicy,
)
from psycopg.conninfo import conninfo_to_dict

from .invariants import Invariants
from .postgres import PostgresJobsUnitOfWork

CONTRACT = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "modelo-de-job-e-maquina-de-estados-no-postgresql/state-machine.json"
)
SUPPORTED = "1.5.0"
BATCH_PROFILE = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "batch-hierarquico-chunking-backpressure-checkpoints-e-retomada/batch-profile.json"
)
BATCH_SUPPORTED = "1.0.0"


def batch_profile(path: Path = BATCH_PROFILE) -> BatchProfile:
    """The admission window of the batch profile (EPIC-018), checked against its version."""
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("version") != BATCH_SUPPORTED:
        raise JobError("invalid_input")
    return BatchProfile.load(document)


def build_jobs(
    dsn: str, plans: PlanAuthority = unavailable_plans, batch: BatchProfile | None = None
) -> Jobs:
    if not conninfo_to_dict(dsn).get("dbname"):
        raise ValueError("database must be explicit")
    return Jobs(PostgresJobsUnitOfWork(dsn), plans, batch or batch_profile())


def _contract() -> dict[str, Any]:
    document: dict[str, Any] = json.loads(CONTRACT.read_text(encoding="utf-8"))
    if document["version"] != SUPPORTED:
        raise JobError("invalid_input")
    return document


def build_engine(dsn: str, owner: str, lease_seconds: int = 60) -> Engine:
    """Engine with the retry policy and containment timeout of the state-machine contract."""
    document = _contract()
    return Engine(
        PostgresJobsUnitOfWork(dsn),
        owner,
        RetryPolicy.load(document["retry"]),
        lease_seconds,
        document["cancellation"]["containment_timeout_seconds"],
    )


def build_dispatcher(dsn: str, publish: Publish) -> Dispatcher:
    return Dispatcher(PostgresJobsUnitOfWork(dsn), publish)


def build_worker(
    dsn: str,
    owner: str,
    handlers: Mapping[str, Handler],
    drain: DrainAuthority,
    lease_seconds: int = 60,
) -> Worker:
    """The single execution core used by the direct loop and the Celery task."""
    return Worker(Runner(build_engine(dsn, owner, lease_seconds), handlers), drain)


def build_reconciler(dsn: str, drain: DrainAuthority) -> DrainReconciler:
    return DrainReconciler(drain, PostgresJobsUnitOfWork(dsn))


def build_invariants(dsn: str) -> Invariants:
    """Read-only invariant checks, with the retry budget of the state-machine contract."""
    return Invariants(PostgresJobsUnitOfWork(dsn), int(_contract()["retry"]["max_attempts"]))
