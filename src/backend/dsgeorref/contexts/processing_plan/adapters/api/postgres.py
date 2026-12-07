"""BC-004 PostgreSQL store. Tables and columns are a closed set; values are bound."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, cast
from uuid import UUID

import psycopg
from dsgeorref.contexts.identity_access.domain.local_identity.credentials import uuid7
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ...application.plans.errors import ApiError

Record = dict[str, Any]
COLUMNS = {
    "processing_plans": "id project_id digest document created_by created_at",
    "requests": "operation principal_id key_hash payload_hash outcome_id created_at",
}


class PlanningStore:
    def __init__(self, connection: psycopg.Connection[Record]) -> None:
        self.connection = connection

    def now(self) -> datetime:
        row = self.connection.execute("SELECT clock_timestamp() AS now").fetchone()
        if row is None:
            raise ApiError("internal_error")
        return cast(datetime, row["now"])

    def new_id(self) -> UUID:
        return uuid7()

    def _checked(self, table: str, fields: Record) -> None:
        if table not in COLUMNS or not fields or not set(fields) <= set(COLUMNS[table].split()):
            raise ApiError("internal_error")

    def get(self, table: str, key: Record) -> Record | None:
        self._checked(table, key)
        where = sql.SQL(" AND ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in key)
        query = sql.SQL("SELECT * FROM planning.{} WHERE {}").format(sql.Identifier(table), where)
        return self.connection.execute(query, list(key.values())).fetchone()

    def insert(self, table: str, record: Record) -> None:
        self._checked(table, record)
        query = sql.SQL("INSERT INTO planning.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, record)),
            sql.SQL(",").join(sql.Placeholder() for _ in record),
        )
        values = [Jsonb(v) if isinstance(v, dict) else v for v in record.values()]
        self.connection.execute(query, values)


class PlanningUnitOfWork:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def __call__(self) -> Iterator[PlanningStore]:
        try:
            with (
                psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5) as conn,
                conn.transaction(),
            ):
                conn.execute("SET LOCAL lock_timeout = '5s'")
                conn.execute("SET LOCAL statement_timeout = '10s'")
                yield PlanningStore(conn)
        except psycopg.errors.UniqueViolation as exc:
            raise ApiError("conflict") from exc
        except psycopg.Error as exc:
            raise ApiError("internal_error") from exc
