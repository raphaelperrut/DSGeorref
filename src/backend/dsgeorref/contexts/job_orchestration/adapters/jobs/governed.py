"""Admission queries of the Resource Governor (EPIC-019), mixed into the jobs store.

All run inside the lease transaction after `lock_governor`, so the view they give is
the one the decision commits against.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

Record = dict[str, Any]
DIMENSIONS = ("memory_bytes", "cpu_millicores", "temp_disk_bytes", "vram_bytes")
SCOPES = ("total", "project", "job")


# What the running attempts hold, per job (the machine, a project and a job add these up).
HELD = """SELECT a.job_id, j.project_id, sum(a.reserved_memory_bytes) AS memory_bytes,
   sum(a.reserved_cpu_millicores) AS cpu_millicores,
   sum(a.reserved_temp_disk_bytes) AS temp_disk_bytes, sum(a.reserved_vram_bytes) AS vram_bytes
 FROM jobs.attempts a JOIN jobs.jobs j ON j.id = a.job_id WHERE a.state = 'running'
 GROUP BY a.job_id, j.project_id"""
# Stages the governor turned away that still ask (deferred again recently).
WAITING = """SELECT u.id, u.job_id, j.project_id, u.kind, u.resource_class, u.waiting_since,
   u.wait_reason, j.priority
 FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id JOIN jobs.items i ON i.id = u.item_id
 WHERE u.wait_reason IS NOT NULL AND u.state = 'pending' AND u.updated_at >= %s
   AND j.state IN ('queued', 'running') AND NOT j.cancel_requested AND NOT j.paused
   AND i.cancel_requested_at IS NULL AND i.paused_at IS NULL
 ORDER BY u.waiting_since, u.id LIMIT %s"""
# VRAM the running attempts hold on each GPU device (EPIC-019 Lote 3).
DEVICES = """SELECT gpu_device, sum(reserved_vram_bytes) AS vram_bytes FROM jobs.attempts
 WHERE state = 'running' AND gpu_device IS NOT NULL GROUP BY gpu_device"""
# The oldest stages waiting for capacity, to offer again when a reservation is returned.
# SKIP LOCKED: the finishing lease never waits for another job's locks.
DEFERRED = """SELECT u.*, j.execution_mode AS job_mode, j.paused AS job_paused
 FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id JOIN jobs.items i ON i.id = u.item_id
 WHERE u.state = 'pending' AND u.not_before > %s
   AND u.wait_reason IN ('memory', 'cpu', 'temp_disk', 'vram', 'interactive_reserve', 'aging',
     'project_quota', 'project_share', 'job_share')
   AND j.state IN ('queued', 'running') AND NOT j.cancel_requested AND NOT j.paused
   AND i.cancel_requested_at IS NULL AND i.paused_at IS NULL
 ORDER BY CASE j.priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,
   u.waiting_since, u.id LIMIT %s FOR UPDATE OF j, u SKIP LOCKED"""
# A project's quota (EPIC-068; no row is the global policy) and its running stages that the
# quota counts: interactive stages are exempt.
QUOTA = """SELECT q.share, q.max_stages,
   (SELECT count(*) FROM jobs.attempts a JOIN jobs.jobs j ON j.id = a.job_id
     JOIN jobs.work_units u ON u.id = a.work_unit_id
     WHERE a.state = 'running' AND j.project_id = %s AND u.resource_class <> 'interactive')
   AS stages
 FROM (SELECT 1) AS one LEFT JOIN jobs.project_quotas q ON q.project_id = %s"""
# What waits and for what, and the kinds that lost leases in the window (GET /admin/governor).
WAIT_COUNTS = """SELECT u.wait_reason, count(*) AS stages FROM jobs.work_units u
 JOIN jobs.jobs j ON j.id = u.job_id
 WHERE u.wait_reason IS NOT NULL AND u.state = 'pending' AND u.updated_at >= %s
   AND j.state IN ('queued', 'running') AND NOT j.cancel_requested AND NOT j.paused
 GROUP BY u.wait_reason ORDER BY u.wait_reason"""
LOST_KINDS = """SELECT u.kind, count(*) AS failures, max(a.finished_at) AS last_failure,
   (SELECT count(*) FROM jobs.attempts r JOIN jobs.work_units ru ON ru.id = r.work_unit_id
     WHERE r.state = 'running' AND ru.kind = u.kind) AS running
 FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id
 WHERE a.state = 'expired' AND a.finished_at >= %s GROUP BY u.kind ORDER BY u.kind"""
RUNNING = "SELECT count(*) AS running FROM jobs.attempts WHERE state = 'running'"
# Leases of a kind lost inside the window (crash, OOM kill, hang) and its live attempts.
CIRCUIT = """SELECT count(*) FILTER (WHERE a.state = 'expired') AS failures,
   max(a.finished_at) FILTER (WHERE a.state = 'expired') AS last_failure,
   count(*) FILTER (WHERE a.state = 'running') AS running
 FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id
 WHERE u.kind = %s AND (a.state = 'running' OR (a.state = 'expired' AND a.finished_at >= %s))"""


class GovernorQueries:
    connection: psycopg.Connection[Record]

    def lock_governor(self) -> None:
        """Serialize admissions (EPIC-019): taken after the job and unit locks, until commit."""
        self.connection.execute("SELECT pg_advisory_xact_lock(hashtext('jobs:governor'))")

    def _one(self, query: str, params: Any) -> Record:
        row = self.connection.execute(query, params).fetchone()
        if row is None:
            raise JobError("authority_unavailable")
        return row

    def held(self, job_id: UUID | None, project_id: UUID | None) -> dict[str, Record]:
        """Reservations of the running attempts: total, project and job."""
        scopes: dict[str, Record] = {k: dict.fromkeys(DIMENSIONS, 0) for k in SCOPES}
        for row in self.connection.execute(HELD).fetchall():
            mine = {"total": True, "project": row["project_id"] == project_id}
            mine["job"] = row["job_id"] == job_id
            for scope in (k for k in SCOPES if mine[k]):
                for name in DIMENSIONS:
                    scopes[scope][name] += int(row[name])
        return scopes

    def reserved(self) -> Record:
        """What the machine has reserved now."""
        return self.held(None, None)["total"]

    def waiting(self, fresh_after: datetime, limit: int = 200) -> list[Record]:
        return list(self.connection.execute(WAITING, (fresh_after, limit)).fetchall())

    def quota(self, project_id: UUID) -> Record:
        return self._one(QUOTA, (project_id, project_id))

    def circuit(self, kind: str, since: datetime) -> Record:
        return self._one(CIRCUIT, (kind, since))

    def devices(self) -> dict[int, int]:
        rows = self.connection.execute(DEVICES).fetchall()
        return {int(row["gpu_device"]): int(row["vram_bytes"]) for row in rows}

    def overview(self, fresh_after: datetime, since: datetime) -> Record:
        """Read-only view for GET /admin/governor: waits by reason, lost kinds, running."""
        return {
            "waiting": list(self.connection.execute(WAIT_COUNTS, (fresh_after,)).fetchall()),
            "kinds": list(self.connection.execute(LOST_KINDS, (since,)).fetchall()),
            "running": int(self._one(RUNNING, ())["running"]),
        }

    def deferred(self, now: datetime, limit: int) -> list[Record]:
        return list(self.connection.execute(DEFERRED, (now, limit)).fetchall())
