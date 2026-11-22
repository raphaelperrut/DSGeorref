"""Disposable PostgreSQL/PostGIS for the BC-013 provenance schema."""

import os

import psycopg
import pytest
from dsgeorref.contexts.artifact_provenance.adapters.backup.migration import migrate
from dsgeorref.contexts.artifact_provenance.adapters.backup.postgres import SqlBackupUnitOfWork
from dsgeorref.contexts.artifact_provenance.application.backup.registry import BackupRegistry
from sqlalchemy.engine import make_url

TABLES = (
    "provenance.requests, provenance.outbox, provenance.retention_events, "
    "provenance.retention_policies, provenance.restore_validations, provenance.backup_sets"
)


@pytest.fixture(scope="session")
def provenance_urls():
    dsn = os.environ.get("WORKSPACE_TEST_DSN") or os.environ["IDENTITY_TEST_DSN"]
    url = os.environ.get("WORKSPACE_MIGRATION_DSN") or os.environ["IDENTITY_MIGRATION_DSN"]
    with psycopg.connect(dsn) as connection:
        assert connection.info.dbname.endswith("_validation")
        assert make_url(url).database == connection.info.dbname
    migrate(url, "upgrade")
    return dsn, url


@pytest.fixture
def registry(provenance_urls):
    dsn, url = provenance_urls
    with psycopg.connect(dsn) as connection:
        # Rows are immutable by trigger; tests reset the disposable schema wholesale.
        connection.execute(f"TRUNCATE {TABLES}")
    return BackupRegistry(SqlBackupUnitOfWork(url))


@pytest.fixture
def sql(provenance_urls):
    def run(query, values=()):
        with psycopg.connect(provenance_urls[0]) as connection:
            cursor = connection.execute(query, values)
            return cursor.fetchall() if cursor.description else []

    return run
