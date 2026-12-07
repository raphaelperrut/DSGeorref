"""Compose BC-010 job services on PostgreSQL; the plan authority fails closed by default."""

import json
import os
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

from dsgeorref.contexts.job_orchestration.application.jobs.dispatch import Dispatcher, Publish
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.governor import (
    CapacitySource,
    Governor,
)
from dsgeorref.contexts.job_orchestration.application.jobs.quotas import Quotas
from dsgeorref.contexts.job_orchestration.application.jobs.runner import (
    Handler,
    Runner,
    Verifier,
)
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
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JobError,
    RetryPolicy,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.scheduling import profile_ref
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import SupervisionProfile
from dsgeorref.contexts.result_reporting.adapters.taxonomy.loading import official_taxonomy
from psycopg.conninfo import conninfo_to_dict

from .invariants import Invariants
from .postgres import PostgresJobsUnitOfWork
from .registry import Registry
from .retrying import taxonomy_classifier
from .supervisor import ProcessSupervisor

CONTRACT = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "modelo-de-job-e-maquina-de-estados-no-postgresql/state-machine.json"
)
SUPPORTED = "1.17.0"
BATCH_PROFILE = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "batch-hierarquico-chunking-backpressure-checkpoints-e-retomada/batch-profile.json"
)
BATCH_SUPPORTED = "1.1.0"
RESOURCES = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "resource-governor-admission-control-e-orcamento-adaptat/resource-profile.json"
)
RESOURCES_SUPPORTED = "1.6.0"
SNAPSHOTS = "dsgeorref.contexts.operations_audit.adapters.hardware.postgres"
SUPERVISION = (
    Path(__file__).resolve().parents[7]
    / "contracts/contexts/job_orchestration/job"
    / "cancelamento-cooperativo-supervisao-de-subprocessos-co/supervision.json"
)
SUPERVISION_SUPPORTED = "1.1.0"


def resource_document(path: Path = RESOURCES) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if document.get("version") != RESOURCES_SUPPORTED:
        raise JobError("invalid_input")
    return document


def resource_profile(path: Path = RESOURCES) -> ResourceProfile:
    """The Resource Governor profile (EPIC-019), checked against its version."""
    return ResourceProfile.load(resource_document(path))


def snapshot_source(dsn: str) -> CapacitySource:
    """The latest hardware snapshot that BC-014 recorded (ResourceSnapshot, API-010)."""
    store = import_module(SNAPSHOTS).PostgresSnapshotStore(dsn)

    def latest() -> dict[str, Any] | None:
        row: dict[str, Any] | None = store.latest()
        return row

    return latest


def build_governor(dsn: str, profile: ResourceProfile | None = None) -> Governor:
    """The governor names the repository's resource profile in its snapshots (EPIC-104);
    a profile given here is named only by the version it declares."""
    if profile is None:
        document = resource_document()
        return Governor(
            ResourceProfile.load(document), snapshot_source(dsn), profile_ref=profile_ref(document)
        )
    return Governor(profile, snapshot_source(dsn))


def batch_profile(path: Path = BATCH_PROFILE) -> BatchProfile:
    """The admission window of the batch profile (EPIC-018), checked against its version."""
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("version") != BATCH_SUPPORTED:
        raise JobError("invalid_input")
    return BatchProfile.load(document)


def build_governor_state(dsn: str) -> Any:
    """What GET /admin/governor reads: one read-only transaction per call (EPIC-019)."""
    governor, uow = build_governor(dsn), PostgresJobsUnitOfWork(dsn)

    def state() -> dict[str, Any]:
        with uow() as store:
            return governor.state(store)

    return state


def build_quotas(dsn: str, profile: ResourceProfile | None = None) -> Quotas:
    return Quotas(PostgresJobsUnitOfWork(dsn), profile or resource_profile())


def build_jobs(
    dsn: str, plans: PlanAuthority = unavailable_plans, batch: BatchProfile | None = None
) -> Jobs:
    if not conninfo_to_dict(dsn).get("dbname"):
        raise ValueError("database must be explicit")
    return Jobs(PostgresJobsUnitOfWork(dsn), plans, batch or batch_profile())


def contract_document() -> dict[str, Any]:
    """The state-machine contract, checked against the version this code supports."""
    document: dict[str, Any] = json.loads(CONTRACT.read_text(encoding="utf-8"))
    if document["version"] != SUPPORTED:
        raise JobError("invalid_input")
    return document


def build_engine(
    dsn: str, owner: str, lease_seconds: int = 60, governor: Governor | None = None
) -> Engine:
    """Engine with the retry policy and containment timeout of the state-machine contract,
    admitting every stage through the Resource Governor (EPIC-019); a transient failure
    retries by itself only if the BC-012 failure taxonomy allows its code (EPIC-030)."""
    document = contract_document()
    retry = {"version": document["version"], "retry": document["retry"]}
    return Engine(
        PostgresJobsUnitOfWork(dsn),
        owner,
        RetryPolicy.load(document["retry"]),
        lease_seconds,
        document["cancellation"]["containment_timeout_seconds"],
        governor or build_governor(dsn),
        batch_profile().checkpoint_retention_seconds,
        profile_ref(retry),  # the retry section of the state-machine contract
        taxonomy_classifier(official_taxonomy()),  # what may retry by itself (EPIC-030)
    )


def supervision_profile(path: Path = SUPERVISION) -> SupervisionProfile:
    """Which kinds run in a supervised child process (EPIC-067), checked against its version."""
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("version") != SUPERVISION_SUPPORTED:
        raise JobError("invalid_input")
    return SupervisionProfile.load(document)


def build_supervisor(
    lease_seconds: int,
    profile: SupervisionProfile | None = None,
    registry: Path | None = None,
) -> ProcessSupervisor:
    """The heartbeat of a supervised stage renews the lease at least twice before it
    expires; supervised kinds need the private registry of live stages on this host
    (DSGEOREF_SUPERVISION_DIR) to reap what a dead worker left."""
    profile = profile or supervision_profile()
    if not profile.kinds:
        return ProcessSupervisor(profile)
    if 2 * profile.heartbeat_seconds > lease_seconds:
        raise ValueError("heartbeat_seconds must be at most half of the lease")
    directory = registry or os.environ.get("DSGEOREF_SUPERVISION_DIR")
    if not directory:
        raise ValueError("supervised kinds need DSGEOREF_SUPERVISION_DIR")
    return ProcessSupervisor(profile, Registry(Path(directory)))


def build_dispatcher(dsn: str, publish: Publish) -> Dispatcher:
    return Dispatcher(PostgresJobsUnitOfWork(dsn), publish)


def build_worker(
    dsn: str,
    owner: str,
    handlers: Mapping[str, Handler],
    drain: DrainAuthority,
    lease_seconds: int = 60,
    supervision: SupervisionProfile | None = None,
    verifier: Verifier | None = None,
) -> Worker:
    """The single execution core used by the direct loop and the Celery task; supervised
    kinds run in a child process of their own (EPIC-067). `verifier` reads a checkpoint's
    content digest (EPIC-066); without one no checkpoint is reused."""
    engine = build_engine(dsn, owner, lease_seconds)
    supervisor = build_supervisor(lease_seconds, supervision)
    supervisor.reap(engine)  # decision 8: what a dead worker left on this host
    return Worker(Runner(engine, handlers, supervisor, verifier), drain)


def build_reconciler(dsn: str, drain: DrainAuthority) -> DrainReconciler:
    return DrainReconciler(drain, PostgresJobsUnitOfWork(dsn))


def build_invariants(dsn: str) -> Invariants:
    """Read-only invariant checks, with the retry budget of the state-machine contract."""
    return Invariants(
        PostgresJobsUnitOfWork(dsn), int(contract_document()["retry"]["max_attempts"])
    )
