"""Production ASGI factory for the currently supported BC-002 operations."""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.accounts import LocalAccounts
from dsgeorref.contexts.identity_access.application.local_identity.federation import Federation
from dsgeorref.contexts.identity_access.application.local_identity.ports import Store
from dsgeorref.contexts.identity_access.application.local_identity.sessions import Sessions
from dsgeorref.contexts.identity_access.application.local_identity.throttling import (
    LoginThrottle,
    LoginThrottleProfile,
)
from dsgeorref.contexts.identity_access.domain.local_identity.federation import OidcProvider
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.identity_access.domain.local_identity.policy import SecurityProfile
from dsgeorref.contexts.identity_access.domain.local_identity.web import WebPolicy
from fastapi import FastAPI, Request
from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .development_http import DevelopmentRoutes
from .http import create_app
from .web import WebResponses

_INSTANCE_RUNTIME = "dsgeorref.contexts.identity_access.adapters.instance_roles.runtime"
_WORKSPACE = "dsgeorref.contexts.project_workspace.adapters.catalog"
_PROVENANCE = "dsgeorref.contexts.artifact_provenance.adapters.backup"
_HARDWARE = "dsgeorref.contexts.operations_audit.adapters.hardware"
_JOBS = "dsgeorref.contexts.job_orchestration.adapters.http"
_PLANNING = "dsgeorref.contexts.processing_plan.adapters.api"
_ADMIN = "dsgeorref.contexts.identity_access.adapters.administration"


def _security_profile(path: Path, *, development: bool = False) -> SecurityProfile:
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile["version"], str) or profile.pop("development", False) is not False:
        raise ValueError("invalid profile version")
    for key in ("session_absolute", "session_idle", "pat_lifetime", "oidc_lifetime"):
        seconds = profile[key]
        if type(seconds) not in (int, float):
            raise ValueError("invalid lifetime")
        profile[key] = timedelta(seconds=seconds)
    if type(profile["io_timeout"]) not in (int, float):
        raise ValueError("invalid timeout")
    return SecurityProfile(**profile, development=development)


def _eligibility_unavailable(_store: Store, _operation: str, _actor: UUID | None) -> bool:
    # No eligibility-dependent operation is registered by this factory.
    raise Denied("internal_error")


def create_production_app() -> FastAPI:
    try:
        dsn = os.environ["DSGEOREF_IDENTITY_DSN"]
        if not conninfo_to_dict(dsn).get("dbname"):
            raise ValueError("database must be explicit")
        profile = _security_profile(Path(os.environ["DSGEOREF_IDENTITY_SECURITY_PROFILE"]))
        web = WebPolicy(os.environ["DSGEOREF_IDENTITY_ORIGIN"])
        replay_key = bytes.fromhex(os.environ["DSGEOREF_IDENTITY_REPLAY_KEY_HEX"])
        policy_path = Path(os.environ["DSGEOREF_IDENTITY_POLICY"])
        transactions = import_module(_INSTANCE_RUNTIME).build_transactions(
            dsn, profile, web, _eligibility_unavailable, replay_key, policy_path
        )
    except (Denied, OSError, KeyError, TypeError, ValueError, OverflowError, ProgrammingError):
        # Startup diagnostics must not print database credentials or signing material.
        raise RuntimeError("Invalid or missing BC-002 runtime configuration") from None
    return create_app(Sessions(transactions), WebResponses(web))


def _project_authority_unavailable(_store: Store, _project: UUID) -> bool:
    raise Denied("internal_error")


@dataclass(frozen=True)
class Composition:
    """Everything a surface needs, composed once from the validated configuration."""

    tx: Any
    policy: WebPolicy
    throttle: LoginThrottle
    controls: Any
    contexts: dict[str, Any]
    hardware: Any
    project_exists: Callable[[Store, UUID], bool]


def _development_settings() -> tuple[str, SecurityProfile, WebPolicy, LoginThrottle]:
    origin = os.environ["DSGEOREF_IDENTITY_ORIGIN"]
    if os.environ["DSGEOREF_IDENTITY_MODE"] != "development" or urlsplit(origin).hostname not in {
        "127.0.0.1",
        "::1",
        "localhost",
    }:
        raise ValueError("development requires a loopback origin")
    profile = _security_profile(
        Path(os.environ["DSGEOREF_IDENTITY_SECURITY_PROFILE"]),
        development=True,
    )
    config = Path(os.environ["DSGEOREF_IDENTITY_THROTTLE_PROFILE"])
    throttle = LoginThrottle(
        LoginThrottleProfile(**json.loads(config.read_text(encoding="utf-8"))),
        bytes.fromhex(os.environ["DSGEOREF_IDENTITY_THROTTLE_KEY_HEX"]),
    )
    dsn = os.environ["DSGEOREF_IDENTITY_DSN"]
    settings = conninfo_to_dict(dsn)
    host = settings.get("host")
    if not settings.get("dbname") or host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("development requires local PostgreSQL")
    address = settings.get("hostaddr", "127.0.0.1" if host == "localhost" else host)
    if address not in {"127.0.0.1", "::1"}:
        raise ValueError("development requires a loopback PostgreSQL address")
    return make_conninfo(dsn, hostaddr=address), profile, WebPolicy(origin), throttle


def compose_development(
    *,
    project_exists: Callable[[Store, UUID], bool] = _project_authority_unavailable,
    installation_authorized: bool = False,
    stage_recovery: Callable[[UUID, str], None] | None = None,
    job_plans: Callable[[UUID, UUID], Any] | None = None,
) -> Composition:
    """The development composition without a transport: the HTTP app and the CLI
    (EPIC-020, BC-016) both run on it, so they share one implementation of every service."""
    try:
        dsn, profile, policy, throttle = _development_settings()
        return _compose(
            dsn,
            profile,
            policy,
            throttle,
            project_exists,
            installation_authorized,
            stage_recovery,
            job_plans,
        )
    except (Denied, OSError, KeyError, TypeError, ValueError, OverflowError, ProgrammingError):
        raise RuntimeError("Invalid or missing BC-002 development configuration") from None


def create_development_app(
    *,
    project_exists: Callable[[Store, UUID], bool] = _project_authority_unavailable,
    installation_authorized: bool = False,
    oidc: tuple[OidcProvider, Callable[[Request], str]] | None = None,
    stage_recovery: Callable[[UUID, str], None] | None = None,
    job_plans: Callable[[UUID, UUID], Any] | None = None,
) -> FastAPI:
    """Enable the Sprint 002 surface with explicit local development configuration.

    `job_plans` is the ProcessingPlan authority for creating jobs; without it (#285)
    creating a job fails closed and the other job operations still work."""
    composition = compose_development(
        project_exists=project_exists,
        installation_authorized=installation_authorized,
        stage_recovery=stage_recovery,
        job_plans=job_plans,
    )
    try:
        return _development_routes(composition, oidc, stage_recovery)
    except (Denied, OSError, KeyError, TypeError, ValueError, OverflowError, ProgrammingError):
        raise RuntimeError("Invalid or missing BC-002 development configuration") from None


def _workspace(tx: Any, dsn: str, objects_dir: str) -> Any:
    """BC-003 with the hostile-ingest settings; no scanner means no asset registration."""
    limit = os.environ.get("DSGEOREF_WORKSPACE_MAX_ASSET_BYTES")
    return import_module(_WORKSPACE + ".runtime").build_workspace(
        tx,
        dsn,
        objects_dir,
        scanner_command=os.environ.get("DSGEOREF_WORKSPACE_SCANNER"),
        **({"max_asset_bytes": limit} if limit else {}),
    )


def _provenance(tx: Any, dsn: str, objects_dir: str) -> Any:
    """BC-013 backup/restore over the same database and workspace object store."""
    backup_dir = os.environ.get("DSGEOREF_BACKUP_DIR")
    if not backup_dir:
        return None
    return import_module(_PROVENANCE + ".runtime").build_provenance(
        tx,
        dsn,
        backup_dir,
        objects_dir,
        os.environ.get("DSGEOREF_PG_BIN"),
        submit=_maintenance(os.environ.get("DSGEOREF_BROKER_URL")),
    )


def _contexts(tx: Any, dsn: str, job_plans: Any) -> tuple[Any, dict[str, Any]]:
    """BC-003 projects/workspace/assets, then BC-013 provenance, BC-004 ProcessingPlans and
    BC-010 jobs on top of it. Unless a plan authority is given, the jobs plan from BC-004.

    Each runtime wraps the BC-002 transactions with its grants; returns the outermost
    transactions and the runtimes keyed by their HTTP adapter module, in order."""
    objects_dir = os.environ.get("DSGEOREF_WORKSPACE_OBJECTS_DIR")
    if not objects_dir:
        return tx, {}
    contexts = {_WORKSPACE: _workspace(tx, dsn, objects_dir)}
    tx = contexts[_WORKSPACE].tx
    provenance = _provenance(tx, dsn, objects_dir)  # None without DSGEOREF_BACKUP_DIR
    if provenance is not None:
        contexts[_PROVENANCE], tx = provenance, provenance.tx
    planning = import_module(_PLANNING + ".runtime").build_planning_on_workspace(
        tx, dsn, contexts[_WORKSPACE]
    )
    contexts[_PLANNING], tx = planning, planning.tx
    if job_plans is None:
        authority = import_module("dsgeorref.contexts.job_orchestration.adapters.jobs.plans")
        job_plans = authority.snapshot_authority(planning.plans.snapshot)
    contexts[_JOBS] = _jobs(tx, dsn, job_plans)
    return contexts[_JOBS].tx, contexts


def _jobs(tx: Any, dsn: str, plans: Any) -> Any:
    # BC-010 REST of jobs (EPIC-017); plans default to the fail-closed authority.
    runtime = import_module(_JOBS + ".runtime")
    if plans is None:
        return runtime.build_job_surface(tx, dsn)
    return runtime.build_job_surface(tx, dsn, plans)


def _maintenance(broker_url: str | None) -> Any:
    """EPIC-015: with a broker, backup and restore validation run on the maintenance queue."""
    if not broker_url:
        return None
    messaging = "dsgeorref.contexts.job_orchestration.adapters.messaging"
    topology = import_module(messaging + ".topology").Topology.load()
    app = import_module(messaging + ".celery_app").build_celery(broker_url, topology)
    return import_module(messaging + ".maintenance").MaintenancePublisher(app, topology)


def _hardware(tx: Any, dsn: str) -> Any:
    """BC-014 hardware preflight over the configured directories (GET /admin/resources)."""
    runtime = import_module(_HARDWARE + ".runtime")
    return runtime.build_hardware(tx, dsn, runtime.directories_from(os.environ))


def _compose(
    dsn: str,
    profile: SecurityProfile,
    policy: WebPolicy,
    throttle: LoginThrottle,
    project_exists: Callable[[Store, UUID], bool],
    installation_authorized: Any,
    stage_recovery: Callable[[UUID, str], None] | None,
    job_plans: Any = None,
) -> Composition:
    from .postgres import PostgresUnitOfWork

    uow = PostgresUnitOfWork(dsn)

    def eligibility(_store: Store, operation: str, actor: UUID | None) -> bool:
        return throttle.admit(uow, operation, actor)

    runtime = import_module(_INSTANCE_RUNTIME)
    replay_key = bytes.fromhex(os.environ["DSGEOREF_IDENTITY_REPLAY_KEY_HEX"])
    if replay_key == throttle.key:
        raise ValueError("distinct throttle and replay keys required")
    tx = runtime.build_transactions(
        dsn,
        profile,
        policy,
        eligibility,
        replay_key,
        Path(os.environ["DSGEOREF_IDENTITY_POLICY"]),
        installation_authorized=installation_authorized is True and callable(stage_recovery),
    )
    tx, controls = import_module(_ADMIN + ".runtime").build_administration(tx)
    tx, contexts = _contexts(tx, dsn, job_plans)
    workspace = contexts.get(_WORKSPACE)
    if workspace is not None and project_exists is _project_authority_unavailable:
        # BC-003 is also the real project authority for BC-002.
        project_exists = workspace.project_exists
    return Composition(tx, policy, throttle, controls, contexts, _hardware(tx, dsn), project_exists)


def _development_routes(composition: Composition, oidc: Any, stage_recovery: Any) -> FastAPI:
    tx, web = composition.tx, WebResponses(composition.policy)
    app = create_app(Sessions(tx), web)
    import_module(_ADMIN + ".http").register(app, composition.controls, web)
    for module, context in composition.contexts.items():
        import_module(module + ".http").register(app, context, web)
    import_module(_HARDWARE + ".http").register(app, composition.hardware, web)
    runtime = import_module(_INSTANCE_RUNTIME)
    memberships = import_module(runtime.APPLICATION + ".memberships").Memberships(
        tx, composition.project_exists
    )
    callback = (Federation(tx, oidc[0]), oidc[1]) if oidc is not None else None
    DevelopmentRoutes(
        tx,
        web,
        LocalAccounts(tx, composition.throttle),
        memberships,
        composition.project_exists,
        callback,
        stage_recovery,
    ).register(app)
    return app
