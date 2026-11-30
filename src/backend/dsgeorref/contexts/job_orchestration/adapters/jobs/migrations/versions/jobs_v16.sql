-- BC-010 jobs schema v16 (EPIC-104 Lote 1, REQ-SRP-001): scheduler snapshots.
-- One append-only row per decision worth replaying: an admission (bound to the attempt it
-- opened), a deferral whose reason changed, or the retry decision when an attempt ended by
-- failure or lost lease. The snapshot is scheduler-snapshot/1: the inputs and the outcome,
-- with the profiles by version and digest; no payload or result reference, no secret.

CREATE TABLE jobs.scheduler_decisions (
 id uuid PRIMARY KEY,
 job_id uuid NOT NULL REFERENCES jobs.jobs(id),
 work_unit_id uuid NOT NULL REFERENCES jobs.work_units(id),
 attempt_id uuid REFERENCES jobs.attempts(id),
 kind text NOT NULL CHECK (kind IN ('admission', 'deferral', 'retry')),
 outcome text NOT NULL CHECK (outcome ~ '^[a-z_]{1,64}$'),
 snapshot jsonb NOT NULL,
 decided_at timestamptz NOT NULL,
 CONSTRAINT scheduler_decisions_attempt CHECK ((kind = 'deferral') = (attempt_id IS NULL)),
 CONSTRAINT scheduler_decisions_admitted CHECK ((kind = 'admission') = (outcome = 'admitted')),
 CONSTRAINT scheduler_decisions_snapshot CHECK (jsonb_typeof(snapshot) = 'object'
   AND snapshot->>'schema' = 'scheduler-snapshot/1' AND snapshot->>'kind' = kind
   AND octet_length(snapshot::text) <= 1048576)
);
-- At most one admission and one retry decision per attempt.
CREATE UNIQUE INDEX scheduler_decisions_once ON jobs.scheduler_decisions (attempt_id, kind)
 WHERE attempt_id IS NOT NULL;
CREATE INDEX scheduler_decisions_job ON jobs.scheduler_decisions (job_id, decided_at, id);

CREATE FUNCTION jobs.guard_scheduler_decision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM jobs.work_units u WHERE u.id = NEW.work_unit_id
    AND u.job_id = NEW.job_id) THEN
  RAISE EXCEPTION 'a scheduler decision belongs to a unit of its job' USING ERRCODE = '23514';
 END IF;
 IF NEW.attempt_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM jobs.attempts a
    WHERE a.id = NEW.attempt_id AND a.work_unit_id = NEW.work_unit_id) THEN
  RAISE EXCEPTION 'a scheduler decision names an attempt of its unit' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_scheduler_decision BEFORE INSERT ON jobs.scheduler_decisions
FOR EACH ROW EXECUTE FUNCTION jobs.guard_scheduler_decision();
CREATE TRIGGER scheduler_decisions_append_only BEFORE UPDATE OR DELETE
ON jobs.scheduler_decisions FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
