"""Read-only check of the BC-010 invariants that span rows (EPIC-016 Lote 2; EPIC-018).

Triggers and CHECK constraints guard each row as it changes. What they cannot see is
the agreement between rows: a lease and its attempt, a unit and its attempt count, an
item and its stages, a job and the outcome of its items, an event and its outbox row.
Migrations also run backfills with the row guards off. `Invariants.run` reads one
consistent snapshot (REPEATABLE READ, READ ONLY), changes nothing and reports every
check with its count of violations and a few offending ids. Each query selects the
ids that violate it.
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
    # A restore decision belongs to an attempt of its unit and names a checkpoint of the same
    # unit (EPIC-066 Lote 2).
    "checkpoint_decision_binding": """SELECT d.id FROM jobs.checkpoint_decisions d
 JOIN jobs.attempts a ON a.id = d.attempt_id
 LEFT JOIN jobs.checkpoints c ON c.id = d.checkpoint_id
 WHERE a.work_unit_id <> d.work_unit_id OR c.work_unit_id <> d.work_unit_id""",
    # A released checkpoint was never reused afterwards (EPIC-066 Lote 3).
    "released_reuse": """SELECT d.id FROM jobs.checkpoint_decisions d
 JOIN jobs.checkpoint_releases r ON r.checkpoint_id = d.checkpoint_id
 WHERE d.outcome = 'reused' AND d.decided_at >= r.released_at""",
    # An admission snapshot opened the attempt it names, when that attempt started, and
    # says what the attempt reserved (EPIC-104 Lote 1).
    "admission_snapshot": """SELECT d.id FROM jobs.scheduler_decisions d
 JOIN jobs.attempts a ON a.id = d.attempt_id
 WHERE d.kind = 'admission' AND (a.work_unit_id <> d.work_unit_id OR a.job_id <> d.job_id
   OR d.decided_at <> a.started_at
   OR (d.snapshot->'outcome'->'need'->>'memory_bytes')::bigint <> a.reserved_memory_bytes)""",
    # The current run never used more attempts than the retry budget.
    "retry_budget": """SELECT u.id FROM jobs.work_units u
 WHERE u.attempts - u.retry_base > %(max_attempts)s""",
    # An item's state is the one its stages derive (EPIC-018), as model.item_state.
    "item_state": """SELECT s.id FROM (SELECT i.id, i.state, i.admitted_at, count(u.id) AS units,
   count(u.id) FILTER (WHERE u.state = 'cancelled') AS cancelled,
   count(u.id) FILTER (WHERE u.state = 'succeeded') AS done,
   count(u.id) FILTER (WHERE u.state IN ('pending', 'running')) AS open,
   count(u.id) FILTER (WHERE u.state IN ('failed', 'quarantined')) AS broken,
   bool_or(u.attempts > 0 OR u.state = 'succeeded') AS started
   FROM jobs.items i LEFT JOIN jobs.work_units u ON u.item_id = i.id GROUP BY i.id) s
 WHERE s.state IS DISTINCT FROM (CASE WHEN s.units = 0 THEN NULL
   WHEN s.admitted_at IS NULL THEN (CASE WHEN s.cancelled > 0 THEN 'cancelled' ELSE 'pending' END)
   WHEN s.done = s.units THEN 'succeeded'
   WHEN s.open > 0 THEN (CASE WHEN s.started THEN 'running' ELSE 'pending' END)
   WHEN s.broken > 0 THEN 'failed' ELSE 'cancelled' END)""",
    # Stages are numbered 0..n-1; a stage runs only after the one before it succeeded,
    # and a stage still blocked after that success was never released.
    "item_chain": """SELECT u.id FROM jobs.work_units u
 JOIN jobs.work_units p ON p.item_id = u.item_id AND p.stage = u.stage - 1
 WHERE (u.state NOT IN ('blocked', 'cancelled') AND p.state <> 'succeeded')
    OR (u.state = 'blocked' AND p.state = 'succeeded')
 UNION ALL SELECT u.item_id FROM jobs.work_units u GROUP BY u.item_id
 HAVING count(*) <> max(u.stage) + 1 OR min(u.stage) <> 0""",
    # An item waiting for admission has nothing runnable: every stage blocked or cancelled.
    "item_waiting": """SELECT u.id FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id
 WHERE i.admitted_at IS NULL AND u.state NOT IN ('blocked', 'cancelled')""",
    # No batch has more open admitted items than its window; while it is open, unpaused and
    # not cancelled, a waiting item means the window is full (EPIC-018 Lote 2).
    "item_window": """SELECT s.id FROM (SELECT j.id, j.state, j.paused, j.cancel_requested,
   j.items_in_flight AS slots,
   count(i.id) FILTER (WHERE i.admitted_at IS NOT NULL AND i.state IN ('pending', 'running'))
     AS busy,
   count(i.id) FILTER (WHERE i.admitted_at IS NULL AND i.state = 'pending') AS waiting
   FROM jobs.jobs j JOIN jobs.items i ON i.job_id = j.id GROUP BY j.id) s
 WHERE s.busy > s.slots OR (s.state IN ('queued', 'running') AND NOT s.paused
   AND NOT s.cancel_requested AND s.waiting > 0 AND s.busy < s.slots)""",
    # A cancelled item runs nothing new: its pending and blocked stages were cancelled.
    "item_cancel": """SELECT u.id FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id
 WHERE i.cancel_requested_at IS NOT NULL AND u.state IN ('pending', 'blocked')""",
    # A paused item started nothing after its pause (EPIC-067 Lote 3).
    "item_pause": """SELECT a.id FROM jobs.attempts a
 JOIN jobs.work_units u ON u.id = a.work_unit_id JOIN jobs.items i ON i.id = u.item_id
 WHERE i.paused_at IS NOT NULL AND a.started_at > i.paused_at""",
    # Only an open job is paused.
    "job_pause": """SELECT j.id FROM jobs.jobs j
 WHERE j.paused AND (j.state NOT IN ('queued', 'running') OR j.cancel_requested)""",
    # A succeeded item publishes the result of its last stage; no other item has one.
    "item_result": """SELECT i.id FROM jobs.items i
 LEFT JOIN LATERAL (SELECT u.result_ref FROM jobs.work_units u WHERE u.item_id = i.id
   ORDER BY u.stage DESC LIMIT 1) last ON true
 WHERE (i.state = 'succeeded' AND i.result_ref IS DISTINCT FROM last.result_ref)
    OR (i.state <> 'succeeded' AND i.result_ref IS NOT NULL)""",
    # The job state is the outcome of its items: open while any item is open, then derived.
    "job_outcome": """SELECT s.id FROM (SELECT j.id, j.state, j.cancel_requested,
   count(i.id) AS items, count(i.id) FILTER (WHERE i.state = 'succeeded') AS done,
   count(i.id) FILTER (WHERE i.state IN ('pending', 'running')) AS open
   FROM jobs.jobs j LEFT JOIN jobs.items i ON i.job_id = j.id GROUP BY j.id) s
 WHERE (CASE WHEN s.items = 0 OR s.open > 0 THEN NULL
   WHEN s.done = s.items THEN 'succeeded'
   WHEN s.cancel_requested AND s.done = 0 THEN 'cancelled'
   WHEN s.done > 0 THEN 'partial' ELSE 'failed' END)
 IS DISTINCT FROM (CASE WHEN s.state IN ('cancelled', 'succeeded', 'partial', 'failed')
   THEN s.state END)""",
    # Progress is the share of units done; stages of an item that ended count as done.
    "job_progress": """SELECT s.id FROM (SELECT j.id, j.progress, count(u.id) AS units,
   count(u.id) FILTER (WHERE i.state NOT IN ('pending', 'running')
     OR u.state NOT IN ('pending', 'running', 'blocked')) AS done
   FROM jobs.jobs j JOIN jobs.work_units u ON u.job_id = j.id
   JOIN jobs.items i ON i.id = u.item_id GROUP BY j.id) s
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
