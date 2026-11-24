-- BC-010 jobs schema v3 (EPIC-016 Lote 1): immutable attempt spec, retry budget per run,
-- cancellation containment, results only on success and compatible checkpoints.
-- Backfills run with the row guards disabled; every guard is enabled again below.

-- Spec of a work unit: plan, plan version and task. Retries never change it (REQ-EPIC-016).
CREATE FUNCTION jobs.unit_spec_digest(job uuid, kind text, payload_ref text, resource_class text)
RETURNS text LANGUAGE sql STABLE AS $$
 SELECT encode(sha256(convert_to(jsonb_build_object(
   'plan_id', j.plan_id, 'plan_version', j.plan_version, 'kind', kind,
   'payload_ref', payload_ref, 'resource_class', resource_class)::text, 'UTF8')), 'hex')
 FROM jobs.jobs j WHERE j.id = job
$$;

ALTER TABLE jobs.jobs DISABLE TRIGGER guard_job;
ALTER TABLE jobs.work_units DISABLE TRIGGER guard_unit;
ALTER TABLE jobs.attempts DISABLE TRIGGER guard_attempt;

ALTER TABLE jobs.jobs ADD COLUMN cancel_requested_at timestamptz;
UPDATE jobs.jobs SET cancel_requested_at = updated_at WHERE cancel_requested;
ALTER TABLE jobs.jobs ADD CONSTRAINT jobs_cancel_requested_at
 CHECK (cancel_requested = (cancel_requested_at IS NOT NULL));

ALTER TABLE jobs.work_units
 ADD COLUMN spec_digest text,
 ADD COLUMN retry_base integer NOT NULL DEFAULT 0,
 ADD COLUMN result_ref text;
UPDATE jobs.work_units
 SET spec_digest = jobs.unit_spec_digest(job_id, kind, payload_ref, resource_class);
ALTER TABLE jobs.work_units
 ALTER COLUMN spec_digest SET NOT NULL,
 ADD CONSTRAINT work_units_spec_digest CHECK (spec_digest ~ '^[0-9a-f]{64}$'),
 ADD CONSTRAINT work_units_retry_base CHECK (retry_base >= 0 AND retry_base <= attempts),
 ADD CONSTRAINT work_units_result_only_on_success
   CHECK (result_ref IS NULL OR (state = 'succeeded' AND length(result_ref) BETWEEN 1 AND 1024));

ALTER TABLE jobs.attempts ADD COLUMN spec_digest text;
UPDATE jobs.attempts a SET spec_digest = u.spec_digest FROM jobs.work_units u WHERE u.id = a.work_unit_id;
ALTER TABLE jobs.attempts
 ALTER COLUMN spec_digest SET NOT NULL,
 ADD CONSTRAINT attempts_spec_digest CHECK (spec_digest ~ '^[0-9a-f]{64}$');

ALTER TABLE jobs.jobs ENABLE TRIGGER guard_job;
ALTER TABLE jobs.work_units ENABLE TRIGGER guard_unit;
ALTER TABLE jobs.attempts ENABLE TRIGGER guard_attempt;

-- The database computes the spec; whatever the caller sends is replaced.
CREATE FUNCTION jobs.set_unit_spec() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 NEW.spec_digest := jobs.unit_spec_digest(NEW.job_id, NEW.kind, NEW.payload_ref, NEW.resource_class);
 RETURN NEW;
END $$;
CREATE TRIGGER set_unit_spec BEFORE INSERT ON jobs.work_units
FOR EACH ROW EXECUTE FUNCTION jobs.set_unit_spec();

CREATE FUNCTION jobs.guard_unit_run() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.spec_digest <> OLD.spec_digest THEN
  RAISE EXCEPTION 'work unit spec is immutable' USING ERRCODE = '23514';
 END IF;
 -- The retry budget restarts only when an explicit resume reopens failed work.
 IF NEW.retry_base <> OLD.retry_base AND NOT (
    OLD.state = 'failed' AND NEW.state = 'pending' AND NEW.retry_base = NEW.attempts) THEN
  RAISE EXCEPTION 'retry budget restarts only on resume' USING ERRCODE = '23514';
 END IF;
 -- A result becomes visible only with the success commit and never changes after it.
 IF NEW.result_ref IS DISTINCT FROM OLD.result_ref AND NOT (
    OLD.result_ref IS NULL AND OLD.state = 'running' AND NEW.state = 'succeeded') THEN
  RAISE EXCEPTION 'result is published only by the success of its attempt' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_unit_run BEFORE UPDATE ON jobs.work_units
FOR EACH ROW EXECUTE FUNCTION jobs.guard_unit_run();

CREATE FUNCTION jobs.set_attempt_spec() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 SELECT spec_digest INTO NEW.spec_digest FROM jobs.work_units WHERE id = NEW.work_unit_id;
 RETURN NEW;
END $$;
CREATE TRIGGER set_attempt_spec BEFORE INSERT ON jobs.attempts
FOR EACH ROW EXECUTE FUNCTION jobs.set_attempt_spec();

CREATE OR REPLACE FUNCTION jobs.guard_attempt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.state <> 'running'
    OR (NEW.id, NEW.work_unit_id, NEW.job_id, NEW.number, NEW.owner, NEW.fencing_token, NEW.started_at, NEW.spec_digest)
       IS DISTINCT FROM (OLD.id, OLD.work_unit_id, OLD.job_id, OLD.number, OLD.owner, OLD.fencing_token, OLD.started_at, OLD.spec_digest) THEN
  RAISE EXCEPTION 'an attempt leaves running exactly once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;

-- Cancellation is withdrawn never, and its time is set once.
CREATE FUNCTION jobs.guard_cancel_time() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.cancel_requested_at IS NOT NULL AND NEW.cancel_requested_at IS DISTINCT FROM OLD.cancel_requested_at THEN
  RAISE EXCEPTION 'cancellation time is set once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_cancel_time BEFORE UPDATE ON jobs.jobs
FOR EACH ROW EXECUTE FUNCTION jobs.guard_cancel_time();
CREATE INDEX jobs_cancel_pending ON jobs.jobs (cancel_requested_at)
 WHERE cancel_requested AND state IN ('running', 'cancelling');

-- Checkpoints: append-only, bound to the attempt that wrote them and to the unit spec.
CREATE TABLE jobs.checkpoints (
 id uuid PRIMARY KEY,
 work_unit_id uuid NOT NULL REFERENCES jobs.work_units(id),
 attempt_id uuid NOT NULL REFERENCES jobs.attempts(id),
 spec_digest text NOT NULL CHECK (spec_digest ~ '^[0-9a-f]{64}$'),
 compat_digest text NOT NULL CHECK (compat_digest ~ '^[0-9a-f]{64}$'),
 ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 1024),
 created_at timestamptz NOT NULL
);
CREATE INDEX checkpoints_latest ON jobs.checkpoints (work_unit_id, compat_digest, created_at DESC, id DESC);
CREATE FUNCTION jobs.guard_checkpoint() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM jobs.attempts a WHERE a.id = NEW.attempt_id
    AND a.work_unit_id = NEW.work_unit_id AND a.state = 'running' AND a.spec_digest = NEW.spec_digest) THEN
  RAISE EXCEPTION 'a checkpoint belongs to the running attempt of the same spec' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_checkpoint BEFORE INSERT ON jobs.checkpoints
FOR EACH ROW EXECUTE FUNCTION jobs.guard_checkpoint();
CREATE TRIGGER checkpoints_append_only BEFORE UPDATE OR DELETE ON jobs.checkpoints
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
