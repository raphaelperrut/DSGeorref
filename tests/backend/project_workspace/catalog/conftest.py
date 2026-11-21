"""Disposable PostgreSQL for the BC-003 workspace schema."""

import os
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
import pytest
from dsgeorref.contexts.project_workspace.adapters.catalog.migration import migrate
from dsgeorref.contexts.project_workspace.adapters.catalog.postgres import (
    PostgresCatalogUnitOfWork,
    uuid7,
)
from dsgeorref.contexts.project_workspace.application.catalog.service import Catalog
from sqlalchemy.engine import make_url

TABLES = (
    "workspace.requests, workspace.outbox, workspace.lineage_edges, workspace.artifact_items, "
    "workspace.artifact_sets, workspace.assets, workspace.objects, "
    "workspace.workspace_roots, workspace.projects"
)


@pytest.fixture(scope="session")
def workspace_dsn():
    dsn = os.environ.get("WORKSPACE_TEST_DSN") or os.environ["IDENTITY_TEST_DSN"]
    migration = os.environ.get("WORKSPACE_MIGRATION_DSN") or os.environ["IDENTITY_MIGRATION_DSN"]
    with psycopg.connect(dsn) as connection:
        # Destructive fixtures only run against the declared validation database.
        assert connection.info.dbname.endswith("_validation")
        assert make_url(migration).database == connection.info.dbname
    migrate(migration, "upgrade")
    return dsn


@dataclass
class World:
    dsn: str
    catalog: Catalog
    uow: PostgresCatalogUnitOfWork
    project: UUID
    other: UUID
    root: UUID

    def sql(self, query: str, values: tuple = ()) -> list[tuple[Any, ...]]:
        with psycopg.connect(self.dsn) as connection:
            cursor = connection.execute(query, values)
            return cursor.fetchall() if cursor.description else []


@pytest.fixture
def world(workspace_dsn, tmp_path):
    project, other, root = uuid7(), uuid7(), uuid7()
    with psycopg.connect(workspace_dsn) as connection:
        connection.execute(f"TRUNCATE {TABLES} CASCADE")
        for identifier, name in ((project, "Projeto A"), (other, "Projeto B")):
            connection.execute(
                "INSERT INTO workspace.projects VALUES (%s,%s,NULL,1,now(),now())",
                (identifier, name),
            )
        connection.execute(
            "INSERT INTO workspace.workspace_roots VALUES (%s,'acervo',%s,true,'{}',1,now(),now())",
            (root, str(tmp_path)),
        )
    uow = PostgresCatalogUnitOfWork(workspace_dsn)
    return World(workspace_dsn, Catalog(uow), uow, project, other, root)
