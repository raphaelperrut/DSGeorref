"""Disposable PostgreSQL from the BC-002 fixtures, with the BC-010 jobs schema."""

import importlib.util
import sys
import uuid
from pathlib import Path

import pytest

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
LEGACY = ROOT / "tests/backend/identity_access/local_identity"
if "local_identity_fixtures" not in sys.modules:
    spec = importlib.util.spec_from_file_location("local_identity_fixtures", LEGACY / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
database = sys.modules["local_identity_fixtures"].database


GIB = 1024**3


def seed_capacity(dsn, cores=64, memory=256 * GIB, disk=1024 * GIB, gpus=()):
    """Record a fresh hardware snapshot, as supervise does (EPIC-019 reads capacity from it).

    The Resource Governor admits nothing without one; tests that are not about capacity
    get a machine large enough never to defer a stage."""
    from datetime import UTC, datetime

    from dsgeorref.contexts.operations_audit.adapters.hardware.migration import (
        migrate as migrate_hardware,
    )
    from dsgeorref.contexts.operations_audit.adapters.hardware.postgres import (
        PostgresSnapshotStore,
    )
    from dsgeorref.contexts.operations_audit.adapters.hardware.runtime import load_catalog
    from dsgeorref.contexts.operations_audit.domain.hardware.model import Snapshot, eligibility

    migrate_hardware(dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    snapshot = Snapshot(
        captured_at=datetime.now(UTC),
        logical_cores=cores,
        architecture="x86_64",
        cpu_model="test",
        memory_total_bytes=memory,
        memory_available_bytes=memory,
        disks={"workspace_objects": (disk, disk)},
        gpu_state="present" if gpus else "absent",
        gpus=tuple(gpus),
    )
    catalog = load_catalog()
    decisions = eligibility(catalog, snapshot)
    baseline = next(d for d in decisions if d["profileId"] == catalog.baseline)
    PostgresSnapshotStore(dsn).record(snapshot, decisions, catalog.version, baseline["available"])


@pytest.fixture
def jobs_db(database):
    import psycopg
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate

    migrate(database.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(database) as connection:
        # TRUNCATE skips the row triggers that keep events and requests append-only.
        connection.execute(
            "TRUNCATE jobs.requests, jobs.outbox, jobs.job_events, jobs.scheduler_decisions, "
            "jobs.checkpoint_decisions, jobs.checkpoint_releases, jobs.checkpoints, jobs.items, "
            "jobs.attempts, jobs.work_units, jobs.jobs"
        )
    seed_capacity(database)
    return database


@pytest.fixture(autouse=True)
def every_snapshot_replays_offline(request):
    """EPIC-104 Lote 2 (REQ-SRP-002): after each test that used the jobs database, every
    scheduler snapshot it recorded with the repository's profiles is computed again
    offline, from the snapshot alone, and must agree with what was recorded."""
    if "jobs_db" not in request.fixturenames:
        yield
        return
    dsn = request.getfixturevalue("jobs_db")
    yield
    import psycopg
    from dsgeorref.contexts.job_orchestration.adapters.jobs.replaying import replay_library
    from dsgeorref.contexts.job_orchestration.domain.jobs.replay import simulate

    with psycopg.connect(dsn) as connection:
        rows = connection.execute(
            "SELECT id, snapshot FROM jobs.scheduler_decisions ORDER BY decided_at, id"
        ).fetchall()
    library = replay_library()
    for decision, snapshot in rows:
        result = simulate(snapshot, library)
        assert result.agrees is not False, (decision, result)


class Plans:
    """Stand-in for the EPIC-029 ProcessingPlan authority."""

    def __init__(self):
        self.known = {}

    def add(self, project, units=2, resource_class="standard"):
        from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec

        plan_id = uuid.uuid4()
        specs = tuple(
            UnitSpec("classic.match", f"plan://{plan_id}/unit/{i}", resource_class)
            for i in range(units)
        )
        self.known[(project, plan_id)] = Plan(plan_id, "1.0.0", specs)
        return plan_id

    def __call__(self, project, plan_id):
        return self.known.get((project, plan_id))


@pytest.fixture
def service(jobs_db):
    from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_jobs

    plans = Plans()
    return build_jobs(jobs_db, plans), plans, jobs_db


@pytest.fixture
def engine(jobs_db):
    from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine

    return build_engine(jobs_db, "worker-a")
