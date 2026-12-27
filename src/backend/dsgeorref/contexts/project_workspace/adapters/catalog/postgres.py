"""BC-003 PostgreSQL store. Identifiers are a closed set; values are bound parameters."""

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, cast
from uuid import UUID

import psycopg
from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

Record = dict[str, Any]
COLUMNS = {
    "projects": (
        "id name description photo_type gsd_m decade revision created_at updated_at "
        "deleted_at deleted_by"
    ),
    "workspace_roots": "id name host_path read_only capabilities revision created_at updated_at",
    "objects": "sha256 size_bytes created_at",
    "assets": (
        "id project_id root_id source_entry_id display_name sha256 state retention extensions "
        "extensions_version revision created_at updated_at"
    ),
    "artifact_sets": (
        "id project_id state manifest_sha256 retention revision created_at updated_at published_at"
    ),
    "artifact_items": "artifact_set_id project_id name media_type sha256",
    "lineage_edges": "project_id child_set_id parent_kind parent_id relation",
    "outbox": "id kind aggregate_id payload payload_version created_at published_at",
    "requests": "operation principal_id key_hash payload_hash outcome_id created_at",
}


_last = 0
_lock = threading.Lock()


def uuid7() -> UUID:
    """Time-ordered identifier (RFC 9562 v7), monotonic within the process (REQ-DBSCHEMA-002)."""
    global _last
    with _lock:
        value = (time.time_ns() // 1_000_000) << 80 | int.from_bytes(os.urandom(10)) >> 2
        value = (value & ~(0xF << 76)) | (0x7 << 76)
        value = (value & ~(0x3 << 62)) | (0x2 << 62)
        if value <= _last:
            # Same millisecond: advance the random tail, keeping version and variant bits.
            value = _last + 1
        _last = value
        return UUID(int=value)


def _bind(value: object) -> object:
    return Jsonb(value) if isinstance(value, dict) else value


class PostgresCatalogStore:
    def __init__(self, connection: psycopg.Connection[Record]) -> None:
        self.connection = connection

    def now(self) -> datetime:
        row = self.connection.execute("SELECT clock_timestamp() AS now").fetchone()
        if row is None:
            raise CatalogError("authority_unavailable")
        return cast(datetime, row["now"])

    def new_id(self) -> UUID:
        return uuid7()

    def _checked(self, table: str, fields: Record) -> None:
        if table not in COLUMNS or not set(fields) <= set(COLUMNS[table].split()) or not fields:
            raise CatalogError("authority_unavailable")

    def _where(self, key: Record) -> sql.Composed:
        return sql.SQL(" AND ").join(
            sql.SQL("{} IS NOT DISTINCT FROM %s").format(sql.Identifier(k)) for k in key
        )

    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None:
        self._checked(table, key)
        there = " AND deleted_at IS NULL" if table == "projects" else ""
        query = sql.SQL("SELECT * FROM workspace.{} WHERE {}{}").format(
            sql.Identifier(table),
            self._where(key),
            sql.SQL(there + (" FOR UPDATE" if lock else "")),
        )
        return self.connection.execute(query, list(key.values())).fetchone()

    def insert(self, table: str, record: Record) -> None:
        self._checked(table, record)
        query = sql.SQL("INSERT INTO workspace.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, record)),
            sql.SQL(",").join(sql.Placeholder() for _ in record),
        )
        self.connection.execute(query, [_bind(value) for value in record.values()])

    def ensure_object(self, digest: str, size_bytes: int, at: datetime) -> None:
        self.connection.execute(
            """INSERT INTO workspace.objects (sha256, size_bytes, created_at)
               VALUES (%s, %s, %s) ON CONFLICT (sha256) DO NOTHING""",
            (digest, size_bytes, at),
        )
        row = self.get("objects", {"sha256": digest})
        if row is None or row["size_bytes"] != size_bytes:
            raise CatalogError("hash_mismatch")

    def update(self, table: str, key: Record, changes: Record) -> None:
        self._checked(table, {**key, **changes})
        query = sql.SQL("UPDATE workspace.{} SET {} WHERE {}").format(
            sql.Identifier(table),
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in changes),
            self._where(key),
        )
        cursor = self.connection.execute(query, [*map(_bind, changes.values()), *key.values()])
        if cursor.rowcount != 1:
            raise CatalogError("transition_not_allowed")

    def page_assets(
        self, project: UUID, prefix: str | None, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Record]:
        """Keyset page; a name prefix uses the (project, lower(name)) index (REQ-CAT-001)."""
        if prefix is None:
            query = """SELECT * FROM workspace.assets WHERE project_id = %s
                       AND (%s::timestamptz IS NULL OR (created_at, id) > (%s, %s))
                       ORDER BY created_at, id LIMIT %s"""
            stamp, last = after if after else (None, None)
            values: tuple[object, ...] = (project, stamp, stamp, last, limit)
        else:
            query = """SELECT * FROM workspace.assets WHERE project_id = %s
                       AND lower(display_name) COLLATE "C" LIKE %s
                       AND (%s::text IS NULL
                            OR (lower(display_name) COLLATE "C", id) > (%s COLLATE "C", %s))
                       ORDER BY lower(display_name) COLLATE "C", id LIMIT %s"""
            pattern = prefix.lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            name, last = (after[0], after[1]) if after else (None, None)
            values = (project, pattern + "%", name, name, last, limit)
        return list(self.connection.execute(query, values).fetchall())

    def stale_sets(self, before: datetime) -> list[Record]:
        return list(
            self.connection.execute(
                """SELECT * FROM workspace.artifact_sets WHERE state = 'staging' AND created_at < %s
               ORDER BY created_at FOR UPDATE SKIP LOCKED""",
                (before,),
            ).fetchall()
        )

    def roots(self) -> list[Record]:
        return list(
            self.connection.execute(
                "SELECT id, name, read_only, capabilities FROM workspace.workspace_roots "
                "ORDER BY name"
            ).fetchall()
        )

    def keep_root(self, name: str, host_path: str) -> None:
        """A folder of the server where people look for photos; the same one is not made twice."""
        now = self.now()
        self.connection.execute(
            "INSERT INTO workspace.workspace_roots"
            " (id, name, host_path, read_only, capabilities, revision, created_at, updated_at)"
            " VALUES (%s, %s, %s, true, '{}', 1, %s, %s) ON CONFLICT DO NOTHING",
            (self.new_id(), name, host_path, now, now),
        )

    def page_projects(
        self, ids: list[UUID], after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Record]:
        stamp, last = after if after else (None, None)
        return list(
            self.connection.execute(
                """SELECT * FROM workspace.projects WHERE id = ANY(%s)
               AND deleted_at IS NULL
               AND (%s::timestamptz IS NULL OR (created_at, id) > (%s, %s))
               ORDER BY created_at, id LIMIT %s""",
                (ids, stamp, stamp, last, limit),
            ).fetchall()
        )


class PostgresCatalogUnitOfWork:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def __call__(self) -> Iterator[PostgresCatalogStore]:
        try:
            with (
                psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5) as conn,
                conn.transaction(),
            ):
                conn.execute("SET LOCAL lock_timeout = '5s'")
                conn.execute("SET LOCAL statement_timeout = '10s'")
                yield PostgresCatalogStore(conn)
        except psycopg.errors.UniqueViolation as exc:
            raise CatalogError("duplicate") from exc
        except (psycopg.errors.CheckViolation, psycopg.errors.RaiseException) as exc:
            raise CatalogError("immutable") from exc
        except psycopg.errors.ForeignKeyViolation as exc:
            raise CatalogError("invalid_input") from exc
        except psycopg.Error as exc:
            raise CatalogError("authority_unavailable") from exc
