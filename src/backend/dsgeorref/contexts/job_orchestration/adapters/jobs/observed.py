"""Read queries of the scheduler's signals (EPIC-069), mixed into the jobs store.

Every metric groups by labels from closed sets only (scheduler-observability.json): a kind
the resource profile does not declare is folded into `other` by PostgreSQL itself, so the
percentiles stay exact.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

Record = dict[str, Any]
JOBS_OPEN = """SELECT j.state, j.paused, count(*) AS count FROM jobs.jobs j
 WHERE j.state IN ('queued', 'running') GROUP BY j.state, j.paused ORDER BY j.state, j.paused"""
STAGES = """SELECT u.resource_class, u.state, count(*) AS count
 FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id
 WHERE j.state IN ('queued', 'running') AND u.state IN ('pending', 'running')
 GROUP BY u.resource_class, u.state ORDER BY u.resource_class, u.state"""
# Stages the governor holds back now, with how long they have waited.
WAITING = """SELECT u.resource_class, u.wait_reason AS reason, count(*) AS stages,
   percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM %(now)s - u.waiting_since))
     AS p50, percentile_cont(0.95) WITHIN GROUP
     (ORDER BY extract(epoch FROM %(now)s - u.waiting_since)) AS p95,
   max(extract(epoch FROM %(now)s - u.waiting_since)) AS max
 FROM jobs.work_units u JOIN jobs.jobs j ON j.id = u.job_id JOIN jobs.items i ON i.id = u.item_id
 WHERE u.state = 'pending' AND u.wait_reason IS NOT NULL AND j.state IN ('queued', 'running')
   AND NOT j.cancel_requested AND NOT j.paused
   AND i.cancel_requested_at IS NULL AND i.paused_at IS NULL
 GROUP BY u.resource_class, u.wait_reason ORDER BY u.resource_class, u.wait_reason"""
# Attempts that ended inside the window, by kind label, class and outcome.
FINISHED = """SELECT CASE WHEN u.kind = ANY(%(kinds)s) THEN u.kind ELSE %(other)s END AS kind,
   u.resource_class, a.state, count(*) AS count,
   percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM a.finished_at - a.started_at))
     AS p50, percentile_cont(0.95) WITHIN GROUP
     (ORDER BY extract(epoch FROM a.finished_at - a.started_at)) AS p95
 FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id
 WHERE a.finished_at IS NOT NULL AND a.finished_at >= %(since)s
 GROUP BY 1, u.resource_class, a.state ORDER BY 1, u.resource_class, a.state"""
# One page of a job's attempts by start time: its timeline (EPIC-069).
ATTEMPT_PAGE = """SELECT a.*, u.kind, u.resource_class, u.stage, i.key AS item_key
 FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id
 LEFT JOIN jobs.items i ON i.id = u.item_id
 WHERE a.job_id = %s ORDER BY a.started_at, a.id OFFSET %s LIMIT %s"""


class ObservedQueries:
    connection: psycopg.Connection[Record]

    def metric_rows(
        self, now: datetime, since: datetime, kinds: list[str], other: str
    ) -> dict[str, list[Record]]:
        """The groups GET /admin/scheduler/metrics shows, all in one transaction."""
        run = self.connection.execute
        values = {"now": now, "since": since, "kinds": kinds, "other": other}
        return {
            "jobs": list(run(JOBS_OPEN).fetchall()),
            "stages": list(run(STAGES).fetchall()),
            "waiting": list(run(WAITING, values).fetchall()),
            "attempts": list(run(FINISHED, values).fetchall()),
        }

    def attempt_page(self, job_id: UUID, start: int, limit: int) -> list[Record]:
        return list(self.connection.execute(ATTEMPT_PAGE, (job_id, start, limit)).fetchall())
