"""The server's own database in the PostgreSQL of this computer (Owner, 2026-12-26, D2).

The administrator's password of PostgreSQL is used once, to make a role and a database that
are only the server's, and is not kept. A role or a database of the same name that this
installation did not make is never touched.
"""

from importlib import import_module
from pathlib import Path

import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory
from dsgeorref.contexts.release_installation.domain.server.config import Database, SetupError
from psycopg import sql
from psycopg.conninfo import make_conninfo

# By schema, in the order they depend on one another.
MIGRATIONS = {
    "identity": "dsgeorref.contexts.identity_access.adapters.local_identity.migration",
    "workspace": "dsgeorref.contexts.project_workspace.adapters.catalog.migration",
    "provenance": "dsgeorref.contexts.artifact_provenance.adapters.backup.migration",
    "planning": "dsgeorref.contexts.processing_plan.adapters.api.migration",
    "jobs": "dsgeorref.contexts.job_orchestration.adapters.jobs.migration",
    "operations": "dsgeorref.contexts.operations_audit.adapters.hardware.migration",
}


def dsn(database: Database, password: str) -> str:
    return make_conninfo(
        host=database.host,
        port=database.port,
        dbname=database.name,
        user=database.user,
        password=password,
    )


def answers(database: Database, password: str) -> bool:
    """Whether the server's own database is already there and lets the server in."""
    try:
        with psycopg.connect(dsn(database, password), connect_timeout=10):
            return True
    except psycopg.OperationalError:
        return False


def create(database: Database, password: str, administrator: tuple[str, str]) -> None:
    try:
        connection = psycopg.connect(
            make_conninfo(
                host=database.host,
                port=database.port,
                dbname="postgres",
                user=administrator[0],
                password=administrator[1],
            ),
            connect_timeout=10,
            autocommit=True,
        )
    except psycopg.OperationalError:
        raise SetupError("postgres", host=database.host, port=database.port) from None
    role, name = sql.Identifier(database.user), sql.Identifier(database.name)
    with connection:
        taken = connection.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = %s)"
            " OR EXISTS (SELECT 1 FROM pg_database WHERE datname = %s)",
            (database.user, database.name),
        ).fetchone()
        if taken is None or taken[0]:
            raise SetupError("database_taken", name=database.name)
        try:
            connection.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(role, sql.Literal(password))
            )
            try:
                connection.execute(
                    sql.SQL(
                        "CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0"
                    ).format(name, role)
                )
            except psycopg.Error:
                connection.execute(sql.SQL("DROP ROLE {}").format(role))
                raise
        except psycopg.Error:
            raise SetupError("database_create", name=database.name) from None


def _known(module: str) -> set[str]:
    """Every version of a schema that this version of the system has the steps to."""
    config = Config()
    folder = Path(str(import_module(module).__file__)).parent / "migrations"
    config.set_main_option("script_location", str(folder))
    return {step.revision for step in ScriptDirectory.from_config(config).walk_revisions()}


def unknown(database: Database, password: str) -> list[str]:
    """The schemas a later version of the system left at a version this one does not know."""
    found = []
    with psycopg.connect(dsn(database, password), connect_timeout=10) as connection:
        for schema, module in MIGRATIONS.items():
            table = sql.Identifier(schema, "alembic_version")
            there = connection.execute(
                "SELECT to_regclass(%s)", (f"{schema}.alembic_version",)
            ).fetchone()
            if there is None or there[0] is None:
                continue
            rows = connection.execute(sql.SQL("SELECT version_num FROM {}").format(table))
            if {str(row[0]) for row in rows} - _known(module):
                found.append(schema)
    return found


def migrate(database: Database, password: str) -> None:
    """Every schema at its newest version; the ones already there stay as they are. With one
    that is newer than this version of the system, nothing is changed in any."""
    if unknown(database, password):
        raise SetupError("database_newer", name=database.name)
    user, host, port = database.user, database.host, database.port
    url = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{database.name}"
    for module in MIGRATIONS.values():
        import_module(module).migrate(url, "upgrade")
