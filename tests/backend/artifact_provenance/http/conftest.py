"""Reuse the BC-002 + BC-003 service fixtures for the EPIC-013 HTTP suite."""

import importlib.util
import sys
from pathlib import Path

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
NAME = "workspace_service_fixtures"
if NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        NAME, ROOT / "tests/backend/project_workspace/services/conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[NAME] = module
    spec.loader.exec_module(module)
fixtures = sys.modules[NAME]
database, world, development_env = fixtures.database, fixtures.world, fixtures.development_env

import psycopg  # noqa: E402
import pytest  # noqa: E402
from dsgeorref.contexts.artifact_provenance.adapters.backup.migration import (  # noqa: E402
    migrate,
)
from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import (  # noqa: E402
    migrate as migrate_jobs,
)
from dsgeorref.contexts.processing_plan.adapters.api.migration import (  # noqa: E402
    migrate as migrate_planning,
)


@pytest.fixture
def backup_env(development_env, monkeypatch, tmp_path):
    w = development_env
    migrate(w.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    migrate_jobs(w.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    migrate_planning(w.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(w.dsn) as connection:
        connection.execute(
            "TRUNCATE provenance.requests, provenance.outbox, provenance.retention_events, "
            "provenance.retention_policies, provenance.restore_validations, provenance.backup_sets"
        )
    monkeypatch.setenv("DSGEOREF_BACKUP_DIR", str(tmp_path / "backups"))
    return w
