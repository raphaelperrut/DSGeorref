"""Reuse the BC-010 job fixtures and the EPIC-016 resilience harness (EPIC-018 Lote 3)."""

import importlib.util
import sys
import uuid
from pathlib import Path

import psycopg

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)


def _load(name, relative):
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / relative)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


fixtures = _load("job_fixtures", "tests/backend/job_orchestration/jobs/conftest.py")
database, jobs_db, service, engine = (
    fixtures.database,
    fixtures.jobs_db,
    fixtures.service,
    fixtures.engine,
)
ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None
