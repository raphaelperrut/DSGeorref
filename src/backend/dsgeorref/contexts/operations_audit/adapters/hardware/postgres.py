"""PostgreSQL store for hardware preflight evidence; values are always bound."""

import json
from typing import Any
from uuid import uuid4

import psycopg
from dsgeorref.contexts.operations_audit.domain.hardware.model import Snapshot
from psycopg.rows import dict_row

COLUMNS = (
    "id, recorded_at, captured_at, profiles_version, resources, eligibility, baseline_available"
)


class PostgresSnapshotStore:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def _connect(self) -> psycopg.Connection[Any]:
        connection = psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)
        connection.execute("SET statement_timeout = '10s'")
        return connection

    def record(
        self, snapshot: Snapshot, decisions: list[dict[str, Any]], version: str, ready: bool
    ) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "INSERT INTO operations.hardware_snapshots "
                "(id, captured_at, profiles_version, resources, eligibility, baseline_available) "
                f"VALUES (%s, %s, %s, %s, %s, %s) RETURNING {COLUMNS}",  # nosec B608
                (
                    uuid4(),
                    snapshot.captured_at,
                    version,
                    json.dumps(snapshot.document(), sort_keys=True),
                    json.dumps(decisions, sort_keys=True),
                    ready,
                ),
            ).fetchone()
        if row is None:
            raise RuntimeError("snapshot was not recorded")
        return dict(row)

    def latest(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                f"SELECT {COLUMNS} FROM operations.hardware_snapshots "  # nosec B608
                "ORDER BY recorded_at DESC, id DESC LIMIT 1"
            ).fetchone()
        return None if row is None else dict(row)
