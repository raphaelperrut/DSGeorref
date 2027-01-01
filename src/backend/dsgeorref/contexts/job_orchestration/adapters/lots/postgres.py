"""The queue of lots in `jobs.lots` (schema v17). One transaction for each unit of work."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, cast
from uuid import UUID

import psycopg
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .kept import PostgresKept


def _bind(value: Any) -> Any:
    return Jsonb(value) if isinstance(value, dict | list) else value


def _hash(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


class PostgresLots(PostgresKept):
    def now(self) -> datetime:
        return cast(datetime, self._rows("SELECT clock_timestamp() AS now")[0]["now"])

    def next_arrival(self) -> int:
        return int(self._rows("SELECT nextval('jobs.lot_arrival') AS n")[0]["n"])

    def get(self, lot_id: UUID, *, lock: bool = False) -> Record | None:
        query = "SELECT * FROM jobs.lots WHERE id = %s AND deleted_at IS NULL"
        found = self._rows(query + (" FOR UPDATE" if lock else ""), lot_id)
        return found[0] if found else None

    def insert(self, lot: Record) -> Record:
        query = sql.SQL("INSERT INTO jobs.lots ({}) VALUES ({}) RETURNING *").format(
            sql.SQL(",").join(map(sql.Identifier, lot)),
            sql.SQL(",").join(sql.Placeholder() for _ in lot),
        )
        made = self.connection.execute(query, [_bind(v) for v in lot.values()]).fetchone()
        if made is None:
            raise LotError("authority_unavailable")
        return made

    def update(self, lot: Record, changes: Record) -> Record:
        given = {**changes, "revision": lot["revision"] + 1, "updated_at": self.now()}
        query = sql.SQL(
            "UPDATE jobs.lots SET {} WHERE id = %s AND revision = %s RETURNING *"
        ).format(sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(name)) for name in given))
        values = [*map(_bind, given.values()), lot["id"], lot["revision"]]
        made = self.connection.execute(query, values).fetchone()
        if made is None:
            raise LotError("transition_not_allowed")
        return made

    def of_project(self, project: UUID) -> list[Record]:
        return self._rows(
            "SELECT * FROM jobs.lots WHERE project_id = %s AND deleted_at IS NULL"
            " ORDER BY created_at, id",
            project,
        )

    def finished(self) -> list[Record]:
        """Every lot that reached its end, the last one first."""
        return self._rows(
            "SELECT * FROM jobs.lots WHERE state = 'succeeded' AND deleted_at IS NULL"
            " ORDER BY finished_at DESC, id"
        )

    def at(self, output: str) -> Record | None:
        """The lot of an output folder."""
        query = "SELECT * FROM jobs.lots WHERE output_path = %s AND deleted_at IS NULL"
        found = self._rows(query, output)
        return found[0] if found else None

    def photo_folders(self) -> list[str]:
        """Of every lot, deleted ones too: where there are photographs of someone."""
        return [r["photos_path"] for r in self._rows("SELECT DISTINCT photos_path FROM jobs.lots")]

    def waiting(self) -> list[Record]:
        return self._rows(
            "SELECT * FROM jobs.lots WHERE state IN ('queued', 'running')"
            " ORDER BY (state = 'running') DESC, arrival"
        )

    def last_finished(self, limit: int) -> list[Record]:
        return self._rows(
            "SELECT * FROM jobs.lots WHERE state = 'succeeded' AND stages <> '[]'"
            " ORDER BY finished_at DESC LIMIT %s",
            limit,
        )

    def replay(self, operation: str, actor: UUID, key: str, payload: Record) -> UUID | None:
        if not 16 <= len(key) <= 128 or not key.strip():
            raise LotError("invalid_input", "Idempotency-Key")
        found = self._rows(
            "SELECT payload_hash, lot_id FROM jobs.lot_requests"
            " WHERE operation = %s AND actor = %s AND key_hash = %s",
            operation,
            actor,
            _hash(key),
        )
        if not found:
            return None
        if found[0]["payload_hash"] != _hash(payload):
            raise LotError("duplicate")
        return cast(UUID, found[0]["lot_id"])

    def remember(
        self, operation: str, actor: UUID, key: str, payload: Record, lot_id: UUID
    ) -> None:
        self.connection.execute(
            "INSERT INTO jobs.lot_requests VALUES (%s, %s, %s, %s, %s)",
            (operation, actor, _hash(key), _hash(payload), lot_id),
        )

    def reviews(self, lot_id: UUID) -> list[Record]:
        return self._rows(
            "SELECT DISTINCT ON (photo) photo, decision, reviewer, at, number"
            " FROM jobs.lot_reviews WHERE lot_id = %s ORDER BY photo, number DESC",
            lot_id,
        )

    def review(self, decision: Record) -> None:
        self.connection.execute(
            "INSERT INTO jobs.lot_reviews"
            " (lot_id, photo, decision, decided_by, reviewer, verdict_sha256) VALUES"
            " (%(lot_id)s, %(photo)s, %(decision)s, %(decided_by)s, %(reviewer)s,"
            " %(verdict_sha256)s)",
            decision,
        )


class PostgresLotUnitOfWork:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def __call__(self) -> Iterator[PostgresLots]:
        try:
            with (
                psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5) as connection,
                connection.transaction(),
            ):
                connection.execute("SET LOCAL lock_timeout = '5s'")
                connection.execute("SET LOCAL statement_timeout = '10s'")
                yield PostgresLots(connection)
        except psycopg.errors.UniqueViolation as error:
            raise LotError("duplicate") from error
        except psycopg.Error as error:
            raise LotError("authority_unavailable") from error
