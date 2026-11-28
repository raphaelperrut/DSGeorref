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


@pytest.fixture
def jobs_db(database):
    import psycopg
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate

    migrate(database.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(database) as connection:
        # TRUNCATE skips the row triggers that keep events and requests append-only.
        connection.execute(
            "TRUNCATE jobs.requests, jobs.outbox, jobs.job_events, jobs.checkpoints, jobs.items, "
            "jobs.attempts, jobs.work_units, jobs.jobs"
        )
    return database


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
