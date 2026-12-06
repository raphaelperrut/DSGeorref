"""Reuse the BC-010 job fixtures (disposable PostgreSQL with schema jobs)."""

import importlib.util
import sys
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
NAME = "job_fixtures"
if NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        NAME, ROOT / "tests/backend/job_orchestration/jobs/conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[NAME] = module
    spec.loader.exec_module(module)
fixtures = sys.modules[NAME]
database, jobs_db, service, engine = (
    fixtures.database,
    fixtures.jobs_db,
    fixtures.service,
    fixtures.engine,
)

import uuid  # noqa: E402

import psycopg  # noqa: E402
import pytest  # noqa: E402
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError  # noqa: E402

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def rejected(code, call, *args, **kwargs):
    with pytest.raises(JobError) as error:
        call(*args, **kwargs)
    assert error.value.code == code


def expire(dsn, unit_id):
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE id = %s",
        (unit_id,),
    )


def ready_now(dsn):
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() - interval '1 second', "
        "revision = revision + 1 WHERE state = 'pending'",
    )


def wait_pids(path, count=1, timeout=30):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and len(lines := path.read_text().split()) >= count:
            return [int(line) for line in lines if line.isdigit()]
        time.sleep(0.05)
    raise AssertionError("the supervised handler never started")


def wait_entries(registry, count=1, timeout=30):
    """The supervisor registers a stage just after starting it, so the handler may write
    its pid before the entry exists: wait for the entry the same way as for the pid."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if len(entries := list(registry.directory.glob("*.json"))) >= count:
            return entries
        time.sleep(0.05)
    raise AssertionError("the supervised stage was never registered")


def running(pid):
    """A zombie is dead: in a container nobody may reap a reparented grandchild."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state not in ("Z", "X")


def stage_events(dsn):
    return sql(
        dsn,
        "SELECT type, payload FROM jobs.job_events "
        "WHERE type IN ('StageKilled', 'OrphanReaped') ORDER BY sequence",
    )
