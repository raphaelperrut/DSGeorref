-- BC-010 jobs schema v7 (EPIC-019 Lote 2): fair admission.
-- A deferred stage remembers since when it waits (aging, REQ-SCH-004); the wait reasons
-- grow with the fairness rules; expired attempts are found by time (circuit breaker).

ALTER TABLE jobs.work_units ADD COLUMN waiting_since timestamptz;
ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_wait_reason_check;
ALTER TABLE jobs.work_units ADD CONSTRAINT work_units_wait_reason_check
 CHECK (wait_reason IS NULL OR wait_reason IN
   ('capacity_unknown','capacity_stale','circuit_open','project_share','job_share',
    'memory','cpu','temp_disk','vram','interactive_reserve','aging'));
ALTER TABLE jobs.work_units ADD CONSTRAINT work_units_waiting_since
 CHECK ((wait_reason IS NULL) = (waiting_since IS NULL));
CREATE INDEX work_units_waiting ON jobs.work_units (waiting_since) WHERE wait_reason IS NOT NULL;
CREATE INDEX attempts_expired ON jobs.attempts (finished_at) WHERE state = 'expired';

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
