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

import os  # noqa: E402

import pytest  # noqa: E402


def brokers():
    """In-memory transport always; the real RabbitMQ when CI provides it."""
    urls = ["memory://"]
    if os.environ.get("FOUNDATION_BROKER_URL"):
        urls.append(os.environ["FOUNDATION_BROKER_URL"])
    return urls


@pytest.fixture(params=brokers(), ids=lambda url: url.split(":")[0])
def broker_url(request):
    return request.param


# Workspace objects too: a backup copies every catalogued object, and other suites leave
# rows whose files lived in their own temporary directories.
PROVENANCE_RESET = """TRUNCATE provenance.requests, provenance.outbox,
  provenance.retention_events, provenance.retention_policies, provenance.restore_validations,
  provenance.backup_sets;
  TRUNCATE workspace.requests, workspace.outbox, workspace.lineage_edges,
  workspace.artifact_items, workspace.artifact_sets, workspace.assets, workspace.objects,
  workspace.workspace_roots, workspace.projects CASCADE"""


@pytest.fixture
def provenance(jobs_db, tmp_path):
    """BC-013 tables, backup and object directories on the same database as the jobs."""
    import psycopg
    from dsgeorref.contexts.artifact_provenance.adapters.backup.migration import (
        migrate as migrate_provenance,
    )
    from dsgeorref.contexts.artifact_provenance.adapters.backup.postgres import (
        SqlBackupUnitOfWork,
    )
    from dsgeorref.contexts.artifact_provenance.application.backup.registry import (
        BackupRegistry,
    )
    from dsgeorref.contexts.project_workspace.adapters.catalog.migration import (
        migrate as migrate_workspace,
    )

    url = jobs_db.replace("postgresql://", "postgresql+psycopg://", 1)
    migrate_workspace(url, "upgrade")
    migrate_provenance(url, "upgrade")
    with psycopg.connect(jobs_db) as connection:
        connection.execute(PROVENANCE_RESET)
    dirs = {"backups": tmp_path / "backups", "objects": tmp_path / "objects"}
    dirs["objects"].mkdir()
    return BackupRegistry(SqlBackupUnitOfWork(url)), dirs, jobs_db
