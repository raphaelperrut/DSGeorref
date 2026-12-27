"""The server's own database in the PostgreSQL of this computer (Owner, 2026-12-26, D2).

The administrator's password of PostgreSQL is used once, to make a role and a database that
are only the server's, and is not kept. A role or a database of the same name that this
installation did not make is never touched.
"""

from importlib import import_module

import psycopg
from dsgeorref.contexts.release_installation.domain.server.config import Database, SetupError
from psycopg import sql
from psycopg.conninfo import make_conninfo

# In the order their schemas depend on one another.
MIGRATIONS = (
    "dsgeorref.contexts.identity_access.adapters.local_identity.migration",
    "dsgeorref.contexts.project_workspace.adapters.catalog.migration",
    "dsgeorref.contexts.artifact_provenance.adapters.backup.migration",
    "dsgeorref.contexts.processing_plan.adapters.api.migration",
    "dsgeorref.contexts.job_orchestration.adapters.jobs.migration",
    "dsgeorref.contexts.operations_audit.adapters.hardware.migration",
)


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


def migrate(database: Database, password: str) -> None:
    """Every schema at its newest version; the ones already there stay as they are."""
    user, host, port = database.user, database.host, database.port
    url = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{database.name}"
    for module in MIGRATIONS:
        import_module(module).migrate(url, "upgrade")
