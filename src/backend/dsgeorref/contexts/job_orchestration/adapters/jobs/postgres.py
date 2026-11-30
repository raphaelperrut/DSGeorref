"""BC-010 PostgreSQL store for schema `jobs`. Identifiers are a closed set; values are bound."""

import os
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any, cast
from uuid import UUID

import psycopg
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .governed import GovernorQueries
from .observed import ObservedQueries

Record = dict[str, Any]
COLUMNS = {
    "jobs": (
        "id project_id plan_id plan_version execution_mode state cancel_requested progress "
        "revision created_by created_at updated_at cancel_requested_at "
        "items_in_flight paused paused_at priority"
    ),
    "work_units": (
        "id job_id position kind payload_ref resource_class state attempts failure_code "
        "revision created_at updated_at lease_owner lease_token lease_expires_at not_before "
        "spec_digest retry_base result_ref item_id stage wait_reason waiting_since"
    ),
    "items": (
        "id job_id position key state failure_code result_ref revision created_at updated_at "
        "admitted_at cancel_requested_at paused_at"
    ),
    "job_events": "id job_id sequence type payload occurred_at",
    "outbox": ("id kind aggregate_id payload payload_version created_at published_at available_at"),
    "attempts": (
        "id work_unit_id job_id number owner fencing_token state failure_code "
        "started_at finished_at spec_digest reserved_memory_bytes reserved_cpu_millicores "
        "reserved_temp_disk_bytes reserved_vram_bytes gpu_device fallback priority"
    ),
    "project_quotas": "project_id share max_stages revision updated_by updated_at",
    "project_quota_changes": (
        "id project_id revision share_from share_to max_stages_from max_stages_to actor changed_at"
    ),
    "checkpoints": (
        "id work_unit_id attempt_id spec_digest compat_digest ref created_at "
        "manifest content_digest"
    ),
    "checkpoint_releases": "checkpoint_id reason released_at",
    "scheduler_decisions": "id job_id work_unit_id attempt_id kind outcome snapshot decided_at",
    "checkpoint_decisions": (
        "id attempt_id work_unit_id checkpoint_id compat_digest outcome mismatch decided_at"
    ),
    "requests": "operation principal_id key_hash payload_hash outcome_id created_at",
}


# The latest changes of a project's quota (EPIC-068), newest first.
QUOTA_CHANGES = """SELECT revision, share_from, share_to, max_stages_from, max_stages_to, actor,
   changed_at FROM jobs.project_quota_changes WHERE project_id = %s
 ORDER BY revision DESC LIMIT %s"""
UNITS = "SELECT * FROM jobs.work_units WHERE job_id = %s ORDER BY position"
UNITS_FOR_UPDATE = UNITS + " FOR UPDATE"
ITEMS = "SELECT * FROM jobs.items WHERE job_id = %s ORDER BY position"
STAGES = "SELECT * FROM jobs.work_units WHERE item_id = %s ORDER BY stage"
# One page of the images of a batch with their stage counts (EPIC-018, get_jobs_jobid_items).
ITEM_PAGE = """SELECT i.*, count(u.id) AS stages,
   count(u.id) FILTER (WHERE u.state = 'succeeded') AS stages_succeeded,
   min(u.wait_reason) FILTER (WHERE u.state = 'pending') AS wait_reason
 FROM jobs.items i JOIN jobs.work_units u ON u.item_id = i.id
 WHERE i.job_id = %s AND i.position >= %s
 GROUP BY i.id ORDER BY i.position LIMIT %s"""
# Runnable units, the higher priority first and then the oldest job (EPIC-068); job and
# unit rows are locked, busy rows skipped.
# A paused job or item and an item whose cancellation was requested start nothing
# (EPIC-018, EPIC-067).
NEXT_READY = """SELECT u.* FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id
 JOIN jobs.items i ON i.id = u.item_id
 WHERE u.state = 'pending' AND (u.not_before IS NULL OR u.not_before <= %s)
   AND u.resource_class = ANY(%s) AND j.execution_mode = ANY(%s)
   AND j.state IN ('queued', 'running') AND NOT j.cancel_requested AND NOT j.paused
   AND i.cancel_requested_at IS NULL AND i.paused_at IS NULL
 ORDER BY CASE j.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,
   j.created_at, j.id, u.position LIMIT 1 FOR UPDATE OF j, u SKIP LOCKED"""
EXPIRED = """SELECT u.* FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id
 WHERE u.state = 'running' AND u.lease_expires_at <= %s
 ORDER BY u.lease_expires_at LIMIT %s FOR UPDATE OF j, u SKIP LOCKED"""
STALE_OFFERS = """SELECT u.* FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id
 JOIN jobs.items i ON i.id = u.item_id
 WHERE u.state = 'pending' AND u.not_before < %s AND j.execution_mode = 'worker'
   AND j.state IN ('queued', 'running') AND NOT j.cancel_requested AND NOT j.paused
   AND i.cancel_requested_at IS NULL AND i.paused_at IS NULL
 ORDER BY u.not_before LIMIT %s FOR UPDATE OF j, u SKIP LOCKED"""
# Running units whose job or item cancellation is older than the containment timeout.
CONTAINABLE = """SELECT u.* FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id
 JOIN jobs.items i ON i.id = u.item_id
 WHERE u.state = 'running' AND ((j.cancel_requested AND j.cancel_requested_at <= %(before)s)
   OR i.cancel_requested_at <= %(before)s)
 ORDER BY LEAST(j.cancel_requested_at, i.cancel_requested_at), u.id LIMIT %(limit)s
 FOR UPDATE OF j, u SKIP LOCKED"""
# A row without a manifest predates jobs_v13 and is never reused (EPIC-066). `released`
# tells a restore that the checkpoint it would reuse was released (Lote 3).
LATEST_CHECKPOINT = """SELECT c.*, EXISTS (SELECT 1 FROM jobs.checkpoint_releases r
   WHERE r.checkpoint_id = c.id) AS released FROM jobs.checkpoints c
 WHERE c.work_unit_id = %s AND c.spec_digest = %s AND c.compat_digest = %s
   AND c.manifest IS NOT NULL
 ORDER BY c.created_at DESC, c.id DESC LIMIT 1"""
# Checkpoints no longer needed (EPIC-066 Lote 3), oldest first, with the reason to release
# them: written before jobs_v13, their unit closed, or their job terminal since `before`.
RELEASABLE = """SELECT c.id, c.ref, c.work_unit_id, u.job_id, CASE
   WHEN c.manifest IS NULL THEN 'legacy_without_manifest'
   WHEN u.state IN ('succeeded', 'cancelled') THEN 'unit_closed'
   ELSE 'retention' END AS reason
 FROM jobs.checkpoints c JOIN jobs.work_units u ON u.id = c.work_unit_id
 JOIN jobs.jobs j ON j.id = u.job_id
 WHERE NOT EXISTS (SELECT 1 FROM jobs.checkpoint_releases r WHERE r.checkpoint_id = c.id)
   AND (c.manifest IS NULL OR u.state IN ('succeeded', 'cancelled')
     OR (j.state IN ('succeeded', 'partial', 'failed', 'cancelled') AND j.updated_at <= %s))
 ORDER BY c.created_at, c.id LIMIT %s"""
# The unit's checkpoints a newer one supersedes (EPIC-066 Lote 3).
UNRELEASED = """SELECT c.id, c.ref, c.work_unit_id FROM jobs.checkpoints c
 WHERE c.work_unit_id = %s AND c.id <> %s
   AND NOT EXISTS (SELECT 1 FROM jobs.checkpoint_releases r WHERE r.checkpoint_id = c.id)
 ORDER BY c.created_at, c.id"""
# Released at most once: a concurrent sweeper that got there first wins.
RELEASE = """INSERT INTO jobs.checkpoint_releases (checkpoint_id, reason, released_at)
 VALUES (%s, %s, %s) ON CONFLICT (checkpoint_id) DO NOTHING RETURNING checkpoint_id"""
# The latest checkpoint of the unit and spec that declares any manifest (EPIC-066 Lote 2):
# what an incompatible restore is compared against.
LATEST_DECLARED = """SELECT * FROM jobs.checkpoints
 WHERE work_unit_id = %s AND spec_digest = %s AND manifest IS NOT NULL
 ORDER BY created_at DESC, id DESC LIMIT 1"""
# Read without a row lock: the transport is called outside any transaction (policy).
NEXT_OUTBOX = """SELECT * FROM jobs.outbox WHERE published_at IS NULL AND available_at <= %s
 AND id <> ALL(%s) ORDER BY available_at, created_at, id LIMIT 1"""
MARK_PUBLISHED = """UPDATE jobs.outbox SET published_at = %s
 WHERE id = %s AND published_at IS NULL"""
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
            value = _last + 1
        _last = value
        return UUID(int=value)


def _bind(value: object) -> object:
    return Jsonb(value) if isinstance(value, dict) else value


class RecoveryQueries:
    """Read queries of lease recovery, containment, drain and checkpoints (EPIC-014..066)."""

    connection: psycopg.Connection[Record]

    def expired(self, now: datetime, limit: int) -> list[Record]:
        return list(self.connection.execute(EXPIRED, (now, limit)).fetchall())

    def stale_offers(self, before: datetime, limit: int) -> list[Record]:
        return list(self.connection.execute(STALE_OFFERS, (before, limit)).fetchall())

    def containable(self, before: datetime, limit: int) -> list[Record]:
        values = {"before": before, "limit": limit}
        return list(self.connection.execute(CONTAINABLE, values).fetchall())

    def running_units(self) -> int:
        """Units holding a lease now; a drain is reconciled only when this is zero."""
        row = self.connection.execute(
            "SELECT count(*) AS running FROM jobs.work_units WHERE state = 'running'"
        ).fetchone()
        if row is None:
            raise JobError("authority_unavailable")
        return int(row["running"])

    def latest_checkpoint(self, unit_id: UUID, spec: str, compat: str) -> Record | None:
        return self.connection.execute(LATEST_CHECKPOINT, (unit_id, spec, compat)).fetchone()

    def latest_declared(self, unit_id: UUID, spec: str) -> Record | None:
        return self.connection.execute(LATEST_DECLARED, (unit_id, spec)).fetchone()

    def releasable(self, before: datetime, limit: int) -> list[Record]:
        return list(self.connection.execute(RELEASABLE, (before, limit)).fetchall())

    def unreleased(self, unit_id: UUID, keep: UUID) -> list[Record]:
        return list(self.connection.execute(UNRELEASED, (unit_id, keep)).fetchall())

    def release(self, checkpoint_id: UUID, reason: str, now: datetime) -> bool:
        row = self.connection.execute(RELEASE, (checkpoint_id, reason, now)).fetchone()
        return row is not None


class PostgresJobStore(RecoveryQueries, GovernorQueries, ObservedQueries):
    def __init__(self, connection: psycopg.Connection[Record]) -> None:
        self.connection = connection

    def now(self) -> datetime:
        row = self.connection.execute("SELECT clock_timestamp() AS now").fetchone()
        if row is None:
            raise JobError("authority_unavailable")
        return cast(datetime, row["now"])

    def new_id(self) -> UUID:
        return uuid7()

    def _checked(self, table: str, fields: Record) -> None:
        if table not in COLUMNS or not fields or not set(fields) <= set(COLUMNS[table].split()):
            raise JobError("authority_unavailable")

    def _where(self, key: Record) -> sql.Composed:
        return sql.SQL(" AND ").join(
            sql.SQL("{} IS NOT DISTINCT FROM %s").format(sql.Identifier(k)) for k in key
        )

    def get(self, table: str, key: Record, *, lock: bool = False) -> Record | None:
        self._checked(table, key)
        query = sql.SQL("SELECT * FROM jobs.{} WHERE {}{}").format(
            sql.Identifier(table), self._where(key), sql.SQL(" FOR UPDATE" if lock else "")
        )
        return self.connection.execute(query, list(key.values())).fetchone()

    def insert(self, table: str, record: Record) -> None:
        self._checked(table, record)
        query = sql.SQL("INSERT INTO jobs.{} ({}) VALUES ({})").format(
            sql.Identifier(table),
            sql.SQL(",").join(map(sql.Identifier, record)),
            sql.SQL(",").join(sql.Placeholder() for _ in record),
        )
        self.connection.execute(query, [_bind(value) for value in record.values()])

    def update(self, table: str, key: Record, changes: Record) -> None:
        self._checked(table, {**key, **changes})
        query = sql.SQL("UPDATE jobs.{} SET {} WHERE {}").format(
            sql.Identifier(table),
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in changes),
            self._where(key),
        )
        cursor = self.connection.execute(query, [*map(_bind, changes.values()), *key.values()])
        if cursor.rowcount != 1:
            raise JobError("stale_revision")

    def quota_changes(self, project_id: UUID, limit: int) -> list[Record]:
        return list(self.connection.execute(QUOTA_CHANGES, (project_id, limit)).fetchall())

    def units(self, job_id: UUID, *, lock: bool = False) -> list[Record]:
        query = UNITS_FOR_UPDATE if lock else UNITS
        return list(self.connection.execute(query, (job_id,)).fetchall())

    def items(self, job_id: UUID) -> list[Record]:
        return list(self.connection.execute(ITEMS, (job_id,)).fetchall())

    def item_page(self, job_id: UUID, start: int, limit: int) -> list[Record]:
        return list(self.connection.execute(ITEM_PAGE, (job_id, start, limit)).fetchall())

    def stages(self, item_id: UUID, *, lock: bool = False) -> list[Record]:
        query = STAGES + (" FOR UPDATE" if lock else "")
        return list(self.connection.execute(query, (item_id,)).fetchall())

    def next_ready(
        self, classes: Sequence[str], modes: Sequence[str], now: datetime
    ) -> Record | None:
        return self.connection.execute(NEXT_READY, (now, list(classes), list(modes))).fetchone()

    def next_outbox(self, now: datetime, skip: list[UUID]) -> Record | None:
        return self.connection.execute(NEXT_OUTBOX, (now, skip)).fetchone()

    def mark_published(self, outbox_id: UUID, now: datetime) -> bool:
        """False when another dispatcher marked it first (both published: at least once)."""
        return self.connection.execute(MARK_PUBLISHED, (now, outbox_id)).rowcount == 1

    def next_sequence(self, job_id: UUID) -> int:
        row = self.connection.execute(
            "SELECT COALESCE(max(sequence), 0) + 1 AS next FROM jobs.job_events WHERE job_id = %s",
            (job_id,),
        ).fetchone()
        if row is None:
            raise JobError("authority_unavailable")
        return int(row["next"])

    def events(self, job_id: UUID, after: int, limit: int) -> list[Record]:
        return list(
            self.connection.execute(
                "SELECT * FROM jobs.job_events WHERE job_id = %s AND sequence > %s "
                "ORDER BY sequence LIMIT %s",
                (job_id, after, limit),
            ).fetchall()
        )


class PostgresJobsUnitOfWork:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    @contextmanager
    def __call__(self) -> Iterator[PostgresJobStore]:
        try:
            with (
                psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5) as connection,
                connection.transaction(),
            ):
                connection.execute("SET LOCAL lock_timeout = '5s'")
                connection.execute("SET LOCAL statement_timeout = '10s'")
                yield PostgresJobStore(connection)
        except psycopg.errors.UniqueViolation as error:
            raise JobError("duplicate") from error
        except psycopg.errors.CheckViolation as error:
            # A trigger refused the change: the database is the last word on transitions.
            raise JobError("transition_not_allowed") from error
        except psycopg.Error as error:
            raise JobError("authority_unavailable") from error
