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
   u.wait_reason
 FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id JOIN jobs.items i ON i.id = u.item_id
 WHERE u.wait_reason IS NOT NULL AND u.state = 'pending' AND u.updated_at >= %s
   AND j.state IN ('queued', 'running') AND NOT j.cancel_requested AND NOT j.paused
   AND i.cancel_requested_at IS NULL
 ORDER BY u.waiting_since, u.id LIMIT %s"""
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

    def circuit(self, kind: str, since: datetime) -> Record:
        return self._one(CIRCUIT, (kind, since))
