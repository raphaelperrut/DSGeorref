"""Read-only check of the BC-010 invariants that span rows (EPIC-016 Lote 2, #197).

Triggers and CHECK constraints guard each row as it changes. What they cannot see is
the agreement between rows: a lease and its attempt, a unit and its attempt count, a
job and the outcome of its units, an event and its outbox row. Migrations also run
backfills with the row guards off. `Invariants.run` reads one consistent snapshot
(REPEATABLE READ, READ ONLY), changes nothing and reports every check with its count
of violations and a few offending ids. Each query selects the ids that violate it.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from psycopg import sql

from .postgres import PostgresJobStore

Record = dict[str, Any]

CHECKS: dict[str, str] = {
    # A running unit holds exactly the lease of one running attempt: same token, same owner.
    "lease_without_attempt": """SELECT u.id FROM jobs.work_units u
 WHERE u.state = 'running' AND NOT EXISTS (SELECT 1 FROM jobs.attempts a
   WHERE a.work_unit_id = u.id AND a.fencing_token = u.lease_token
     AND a.owner = u.lease_owner AND a.state = 'running')""",
    # An attempt still running belongs to the current lease of a running unit.
    "attempt_without_lease": """SELECT a.id FROM jobs.attempts a
 JOIN jobs.work_units u ON u.id = a.work_unit_id
 WHERE a.state = 'running' AND (u.state <> 'running' OR u.lease_token <> a.fencing_token)""",
    # attempts counts one row per acquisition, numbered 1..n, all of the unit's job.
    "attempt_count": """SELECT u.id FROM jobs.work_units u
 LEFT JOIN jobs.attempts a ON a.work_unit_id = u.id
 GROUP BY u.id, u.attempts, u.job_id
 HAVING count(a.id) <> u.attempts OR COALESCE(max(a.number), 0) <> u.attempts
    OR bool_or(a.job_id <> u.job_id)""",
    # The spec is the one PostgreSQL computes, and every attempt repeats it.
    "spec_drift": """SELECT u.id FROM jobs.work_units u
 WHERE u.spec_digest IS DISTINCT FROM
   jobs.unit_spec_digest(u.job_id, u.kind, u.payload_ref, u.resource_class)
 UNION ALL SELECT a.id FROM jobs.attempts a JOIN jobs.work_units u ON u.id = a.work_unit_id
 WHERE a.spec_digest <> u.spec_digest""",
    # A checkpoint was written by an attempt of its own unit, under the unit spec.
    "checkpoint_binding": """SELECT c.id FROM jobs.checkpoints c
 JOIN jobs.attempts a ON a.id = c.attempt_id JOIN jobs.work_units u ON u.id = c.work_unit_id
 WHERE a.work_unit_id <> c.work_unit_id OR c.spec_digest <> u.spec_digest""",
    # The current run never used more attempts than the retry budget.
    "retry_budget": """SELECT u.id FROM jobs.work_units u
 WHERE u.attempts - u.retry_base > %(max_attempts)s""",
    # The job state is the outcome of its units: open while any unit is open, then derived.
    "job_outcome": """SELECT s.id FROM (SELECT j.id, j.state, j.cancel_requested,
   count(u.id) AS units, count(u.id) FILTER (WHERE u.state = 'succeeded') AS done,
   count(u.id) FILTER (WHERE u.state IN ('pending', 'running')) AS open
   FROM jobs.jobs j LEFT JOIN jobs.work_units u ON u.job_id = j.id GROUP BY j.id) s
 WHERE (CASE WHEN s.units = 0 OR s.open > 0 THEN NULL
   WHEN s.done = s.units THEN 'succeeded'
   WHEN s.cancel_requested AND s.done = 0 THEN 'cancelled'
   WHEN s.done > 0 THEN 'partial' ELSE 'failed' END)
 IS DISTINCT FROM (CASE WHEN s.state IN ('cancelled', 'succeeded', 'partial', 'failed')
   THEN s.state END)""",
    # Progress is the share of units no longer pending or running (6 decimal places).
    "job_progress": """SELECT s.id FROM (SELECT j.id, j.progress, count(u.id) AS units,
   count(u.id) FILTER (WHERE u.state NOT IN ('pending', 'running')) AS done
   FROM jobs.jobs j JOIN jobs.work_units u ON u.job_id = j.id GROUP BY j.id) s
 WHERE abs(s.progress - s.done::numeric / s.units) > 0.000001""",
    # Events are numbered 1..n per job.
    "event_sequence": """SELECT e.job_id AS id FROM jobs.job_events e GROUP BY e.job_id
 HAVING count(*) <> max(e.sequence)""",
    # Every event left through the outbox in the same transaction.
    "event_outbox": """SELECT e.id FROM jobs.job_events e WHERE NOT EXISTS (
 SELECT 1 FROM jobs.outbox o WHERE o.kind = 'JobEvent' AND o.aggregate_id = e.job_id
   AND o.payload ->> 'event_id' = e.id::text)""",
}

COUNTED = "SELECT v.id::text AS id, count(*) OVER () AS total FROM ({}) v ORDER BY 1 LIMIT {}"


class Invariants:
    def __init__(
        self,
        uow: Callable[[], AbstractContextManager[PostgresJobStore]],
        max_attempts: int,
        sample: int = 5,
    ) -> None:
        if any(type(v) is not int or v < 1 for v in (max_attempts, sample)):
            raise ValueError("max_attempts and sample must be positive integers")
        self.uow, self.max_attempts, self.sample = uow, max_attempts, sample

    def run(self) -> Record:
        """{"ok": bool, "checks": {name: {"violations": n, "sample": [ids]}}}."""
        checks: Record = {}
        with self.uow() as store:
            connection = store.connection
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            for name, query in CHECKS.items():
                statement = sql.SQL(COUNTED).format(sql.SQL(query), sql.Literal(self.sample))
                rows = connection.execute(statement, {"max_attempts": self.max_attempts})
                found = rows.fetchall()
                checks[name] = {
                    "violations": int(found[0]["total"]) if found else 0,
                    "sample": [row["id"] for row in found],
                }
        return {"ok": all(c["violations"] == 0 for c in checks.values()), "checks": checks}
