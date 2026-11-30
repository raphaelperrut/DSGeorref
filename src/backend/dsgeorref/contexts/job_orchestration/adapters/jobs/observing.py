"""Compose the scheduler's signals (EPIC-069) from their versioned profile and PostgreSQL."""

import json
from pathlib import Path

from dsgeorref.contexts.job_orchestration.application.jobs.observability import SchedulerMetrics
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.observability import ObservabilityProfile

from .postgres import PostgresJobsUnitOfWork
from .runtime import resource_profile

OBSERVABILITY = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "observabilidade-slos-e-diagnostico-do-scheduler/scheduler-observability.json"
)
OBSERVABILITY_SUPPORTED = "1.0.0"


def observability_profile(path: Path = OBSERVABILITY) -> ObservabilityProfile:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("version") != OBSERVABILITY_SUPPORTED:
        raise JobError("invalid_input")
    return ObservabilityProfile.load(document)


def build_metrics(dsn: str, resources: ResourceProfile | None = None) -> SchedulerMetrics:
    """What GET /admin/scheduler/metrics reads (EPIC-069)."""
    return SchedulerMetrics(
        PostgresJobsUnitOfWork(dsn), resources or resource_profile(), observability_profile()
    )
