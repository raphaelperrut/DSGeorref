-- BC-010 jobs schema v2 (EPIC-014 Lote 2): leases with fencing, attempts and retry backoff.
ALTER TABLE jobs.work_units
 ADD COLUMN lease_owner text,
 ADD COLUMN lease_token bigint NOT NULL DEFAULT 0 CHECK (lease_token >= 0),
 ADD COLUMN lease_expires_at timestamptz,
 ADD COLUMN not_before timestamptz,
 ADD CONSTRAINT work_units_lease_only_while_running CHECK (
   (state = 'running') = (lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL));
CREATE INDEX work_units_ready ON jobs.work_units (resource_class, not_before) WHERE state = 'pending';
CREATE INDEX work_units_leased ON jobs.work_units (lease_expires_at) WHERE state = 'running';

CREATE TABLE jobs.attempts (
 id uuid PRIMARY KEY,
 work_unit_id uuid NOT NULL REFERENCES jobs.work_units(id),
 job_id uuid NOT NULL REFERENCES jobs.jobs(id),
 number integer NOT NULL CHECK (number >= 1),
 owner text NOT NULL CHECK (length(owner) > 0),
 fencing_token bigint NOT NULL CHECK (fencing_token >= 1),
 state text NOT NULL CHECK (state IN ('running','succeeded','failed','cancelled','expired','quarantined')),
 failure_code text,
 started_at timestamptz NOT NULL,
 finished_at timestamptz,
 CHECK ((state = 'running') = (finished_at IS NULL)),
 UNIQUE (work_unit_id, number),
 UNIQUE (work_unit_id, fencing_token)
);

CREATE OR REPLACE FUNCTION jobs.guard_unit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.id <> OLD.id OR NEW.job_id <> OLD.job_id OR NEW.position <> OLD.position
    OR NEW.kind <> OLD.kind OR NEW.payload_ref <> OLD.payload_ref
    OR NEW.resource_class <> OLD.resource_class OR NEW.created_at <> OLD.created_at THEN
  RAISE EXCEPTION 'immutable work unit identity' USING ERRCODE = '23514';
 END IF;
 IF NEW.revision <> OLD.revision + 1 OR NEW.attempts < OLD.attempts THEN
  RAISE EXCEPTION 'revision and attempts only advance' USING ERRCODE = '23514';
 END IF;
 IF NEW.state <> OLD.state AND NOT EXISTS (SELECT 1 FROM jobs.unit_transitions
    WHERE from_state = OLD.state AND to_state = NEW.state) THEN
  RAISE EXCEPTION 'work unit transition % -> % not allowed', OLD.state, NEW.state USING ERRCODE = '23514';
 END IF;
 -- Fencing: the token only grows, and a new lease always gets a new token.
 IF NEW.lease_token < OLD.lease_token
    OR (OLD.state <> 'running' AND NEW.state = 'running' AND NEW.lease_token <= OLD.lease_token) THEN
  RAISE EXCEPTION 'fencing token must advance on every lease' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION jobs.guard_attempt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.state <> 'running'
    OR (NEW.id, NEW.work_unit_id, NEW.job_id, NEW.number, NEW.owner, NEW.fencing_token, NEW.started_at)
       IS DISTINCT FROM (OLD.id, OLD.work_unit_id, OLD.job_id, OLD.number, OLD.owner, OLD.fencing_token, OLD.started_at) THEN
  RAISE EXCEPTION 'an attempt leaves running exactly once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_attempt BEFORE UPDATE OR DELETE ON jobs.attempts
FOR EACH ROW EXECUTE FUNCTION jobs.guard_attempt();

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;

-- Dispatch: a TaskReady row becomes publishable at available_at (retry backoff).
ALTER TABLE jobs.outbox ADD COLUMN available_at timestamptz NOT NULL DEFAULT '-infinity';
CREATE INDEX outbox_ready ON jobs.outbox (available_at, created_at, id) WHERE published_at IS NULL;
CREATE OR REPLACE FUNCTION jobs.guard_outbox() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.published_at IS NOT NULL OR NEW.published_at IS NULL
    OR (NEW.id, NEW.kind, NEW.aggregate_id, NEW.payload, NEW.payload_version, NEW.created_at, NEW.available_at)
       IS DISTINCT FROM (OLD.id, OLD.kind, OLD.aggregate_id, OLD.payload, OLD.payload_version, OLD.created_at, OLD.available_at) THEN
  RAISE EXCEPTION 'outbox rows only gain published_at once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
