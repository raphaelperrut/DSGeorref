"""Compose the scheduler's signals (EPIC-069) from their versioned profile and PostgreSQL."""

import json
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.application.jobs.diagnosis import JobDiagnosis
from dsgeorref.contexts.job_orchestration.application.jobs.observability import (
    JobProgress,
    SchedulerMetrics,
)
from dsgeorref.contexts.job_orchestration.application.jobs.slos import SchedulerSlos
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.job_orchestration.domain.jobs.observability import (
    EtaProfile,
    ObservabilityProfile,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.slos import SloProfile

from .postgres import PostgresJobsUnitOfWork
from .runtime import batch_profile, resource_profile

OBSERVABILITY = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "observabilidade-slos-e-diagnostico-do-scheduler/scheduler-observability.json"
)
OBSERVABILITY_SUPPORTED = "1.2.0"


def observability_document(path: Path = OBSERVABILITY) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if document.get("version") != OBSERVABILITY_SUPPORTED:
        raise JobError("invalid_input")
    return document


def observability_profile(path: Path = OBSERVABILITY) -> ObservabilityProfile:
    return ObservabilityProfile.load(observability_document(path))


def eta_profile(path: Path = OBSERVABILITY) -> EtaProfile:
    return EtaProfile.load(observability_document(path))


def build_metrics(dsn: str, resources: ResourceProfile | None = None) -> SchedulerMetrics:
    """What GET /admin/scheduler/metrics reads (EPIC-069)."""
    return SchedulerMetrics(
        PostgresJobsUnitOfWork(dsn), resources or resource_profile(), observability_profile()
    )


def build_progress(dsn: str) -> JobProgress:
    """What GET /jobs/{jobId}/progress reads (EPIC-069 Lote 3): the job's admission window
    is the most it may run at once."""
    return JobProgress(PostgresJobsUnitOfWork(dsn), eta_profile(), batch_profile().items_in_flight)


def slo_profile(path: Path = OBSERVABILITY) -> SloProfile:
    return SloProfile.load(observability_document(path))


def build_slos(dsn: str, resources: ResourceProfile | None = None) -> SchedulerSlos:
    """What GET /admin/scheduler/slos reads (EPIC-069 Lote 4)."""
    other = observability_profile().other_kind
    profile = resources or resource_profile()
    return SchedulerSlos(PostgresJobsUnitOfWork(dsn), profile, slo_profile(), other)


def build_diagnosis(dsn: str, resources: ResourceProfile | None = None) -> JobDiagnosis:
    """What GET /jobs/{jobId}/diagnosis reads (EPIC-069 Lote 5)."""
    return JobDiagnosis(PostgresJobsUnitOfWork(dsn), resources or resource_profile())
