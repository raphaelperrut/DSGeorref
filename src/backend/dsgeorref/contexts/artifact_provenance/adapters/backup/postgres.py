"""BC-013 store on SQLAlchemy 2 Core with explicit SQL (REQ-TOOL-004).

Table and column names come from a closed allowlist; every value is a bound parameter.
"""

import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.artifact_provenance.domain.backup.model import BackupError
from sqlalchemy import Connection, Engine, create_engine, exc, text

Record = dict[str, Any]
COLUMNS = {
    "backup_sets": (
        "id label classes state manifest_sha256 manifest manifest_version failure_reason "
        "requested_by revision created_at updated_at deleted_at"
    ),
    "restore_validations": (
        "id backup_set_id target_profile state findings requested_by revision created_at updated_at"
    ),
    "retention_policies": "backup_class keep_last max_age_days revision updated_by updated_at",
    "retention_events": "id backup_set_id action reason policy_revision actor_id occurred_at",
    "outbox": "id kind aggregate_id payload payload_version created_at published_at",
    "requests": "operation principal_id key_hash payload_hash outcome_id created_at",
}
JSONB = {("backup_sets", "manifest"), ("outbox", "payload")}
_last, _lock = 0, threading.Lock()


def uuid7() -> UUID:
    """Time-ordered identifier, monotonic within the process (REQ-DBSCHEMA-002)."""
    global _last
    with _lock:
        value = (time.time_ns() // 1_000_000) << 80 | int.from_bytes(os.urandom(10)) >> 2
        value = (value & ~(0xF << 76)) | (0x7 << 76)
        value = (value & ~(0x3 << 62)) | (0x2 << 62)
        value = max(value, _last + 1)
        _last = value
        return UUID(int=value)


def _checked(table: str, fields: Record) -> None:
    if table not in COLUMNS or not fields or not set(fields) <= set(COLUMNS[table].split()):
        raise BackupError("authority_unavailable")


def _value(table: str, column: str, value: object) -> object:
    if (table, column) in JSONB and value is not None:
        return json.dumps(value, sort_keys=True)
    return value


def _placeholder(table: str, column: str) -> str:
    return f"CAST(:{column} AS jsonb)" if (table, column) in JSONB else f":{column}"


class SqlBackupStore:
    def __init__(self, connection: Connection) -> None:
        self.connection = connection

    def now(self) -> datetime:
        now: datetime = self.connection.execute(text("SELECT clock_timestamp()")).scalar_one()
        return now

    def new_id(self) -> UUID:
        return uuid7()

    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None:
        _checked(table, key)
        where = " AND ".join(f"{column} = :{column}" for column in key)
        # table and columns pass _checked (closed allowlist); values are bound
        query = f"SELECT * FROM provenance.{table} WHERE {where}" + (" FOR UPDATE" if lock else "")  # nosec B608
        row = self.connection.execute(text(query), key).mappings().first()
        return dict(row) if row else None

    def rows(self, query: str, values: Record | None = None) -> list[Record]:
        """Explicit read-only SQL owned by this adapter (never caller-built)."""
        return [dict(row) for row in self.connection.execute(text(query), values or {}).mappings()]

    def insert(self, table: str, record: Record) -> None:
        _checked(table, record)
        columns = ", ".join(record)
        values = ", ".join(_placeholder(table, column) for column in record)
        self.connection.execute(
            text(f"INSERT INTO provenance.{table} ({columns}) VALUES ({values})"),  # nosec B608
            {column: _value(table, column, value) for column, value in record.items()},
        )

    def update(self, table: str, key: Record, changes: Record) -> None:
        _checked(table, {**key, **changes})
        assignments = ", ".join(f"{c} = {_placeholder(table, c)}" for c in changes)
        where = " AND ".join(f"{column} = :key_{column}" for column in key)
        values = {c: _value(table, c, v) for c, v in changes.items()}
        values |= {f"key_{column}": value for column, value in key.items()}
        result = self.connection.execute(
            text(f"UPDATE provenance.{table} SET {assignments} WHERE {where}"),  # nosec B608
            values,
        )
        if result.rowcount != 1:
            raise BackupError("transition_not_allowed")


class SqlBackupUnitOfWork:
    def __init__(self, target: str) -> None:
        """Accepts a SQLAlchemy URL or any libpq connection string (URI or key=value)."""
        if target.startswith("postgresql+"):
            self.engine: Engine = create_engine(target, pool_pre_ping=True)
        else:
            self.engine = create_engine(
                "postgresql+psycopg://",
                creator=lambda: psycopg.connect(target),
                pool_pre_ping=True,
            )

    @contextmanager
    def __call__(self) -> Iterator[SqlBackupStore]:
        try:
            with self.engine.begin() as connection:
                connection.execute(text("SET LOCAL lock_timeout = '5s'"))
                connection.execute(text("SET LOCAL statement_timeout = '30s'"))
                yield SqlBackupStore(connection)
        except exc.IntegrityError as error:
            code = getattr(error.orig, "sqlstate", None)
            raise BackupError("duplicate" if code == "23505" else "immutable") from error
        except exc.SQLAlchemyError as error:
            raise BackupError("authority_unavailable") from error
