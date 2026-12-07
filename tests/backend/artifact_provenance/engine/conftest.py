"""Identity, workspace, provenance, jobs and planning schemas plus object and backup
directories."""

import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from dsgeorref.contexts.artifact_provenance.adapters.backup.engine import (
    BackupEngine,
    EngineSettings,
    locator,
)
from dsgeorref.contexts.artifact_provenance.adapters.backup.migration import migrate as provenance
from dsgeorref.contexts.artifact_provenance.adapters.backup.postgres import SqlBackupUnitOfWork
from dsgeorref.contexts.artifact_provenance.adapters.backup.verifier import RestoreVerifier
from dsgeorref.contexts.artifact_provenance.application.backup.registry import BackupRegistry
from dsgeorref.contexts.identity_access.adapters.local_identity.migration import migrate as identity
from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate as jobs
from dsgeorref.contexts.processing_plan.adapters.api.migration import migrate as planning
from dsgeorref.contexts.project_workspace.adapters.catalog.migration import migrate as workspace

RESET = """TRUNCATE provenance.requests, provenance.outbox, provenance.retention_events,
  provenance.retention_policies, provenance.restore_validations, provenance.backup_sets;
  TRUNCATE workspace.requests, workspace.outbox, workspace.lineage_edges, workspace.artifact_items,
  workspace.artifact_sets, workspace.assets, workspace.objects, workspace.workspace_roots,
  workspace.projects CASCADE"""


@dataclass
class Backups:
    dsn: str
    url: str
    registry: BackupRegistry
    engine: BackupEngine
    verifier: RestoreVerifier
    objects: Path
    digests: list[str]

    def sql(self, query: str, values: tuple = ()) -> list[Any]:
        with psycopg.connect(self.dsn) as connection:
            cursor = connection.execute(query, values)
            return cursor.fetchall() if cursor.description else []


def put_object(dsn: str, objects: Path, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    target = objects / locator(digest)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO workspace.objects (sha256, size_bytes, created_at) VALUES (%s,%s,now())",
            (digest, len(content)),
        )
    return digest


@pytest.fixture
def backups(tmp_path):
    dsn = os.environ.get("WORKSPACE_TEST_DSN") or os.environ["IDENTITY_TEST_DSN"]
    url = os.environ.get("WORKSPACE_MIGRATION_DSN") or os.environ["IDENTITY_MIGRATION_DSN"]
    with psycopg.connect(dsn) as connection:
        assert connection.info.dbname.endswith("_validation")
    for migrate in (identity, workspace, provenance, jobs, planning):
        migrate(url, "upgrade")
    with psycopg.connect(dsn) as connection:
        connection.execute(RESET)
    objects = tmp_path / "objetos"
    digests = [put_object(dsn, objects, f"cena {i}".encode() * 100) for i in range(3)]
    registry = BackupRegistry(SqlBackupUnitOfWork(url))
    pg_bin = os.environ.get("DSGEOREF_PG_BIN")
    settings = EngineSettings(dsn, tmp_path / "backups", objects, Path(pg_bin) if pg_bin else None)
    engine = BackupEngine(registry, settings)
    yield Backups(dsn, url, registry, engine, RestoreVerifier(engine), objects, digests)
    shutil.rmtree(tmp_path / "backups", ignore_errors=True)
