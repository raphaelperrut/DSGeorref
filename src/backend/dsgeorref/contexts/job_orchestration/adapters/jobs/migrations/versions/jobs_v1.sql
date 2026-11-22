-- BC-010 jobs schema v1 (EPIC-014): jobs, work units, events, outbox and idempotency.
-- PostgreSQL is the authority for job state; transitions are validated here as well.
CREATE TABLE jobs.job_transitions (from_state text NOT NULL, to_state text NOT NULL,
  PRIMARY KEY (from_state, to_state));
INSERT INTO jobs.job_transitions VALUES
 ('queued','running'),('queued','cancelling'),('queued','cancelled'),('queued','failed'),
 ('running','cancelling'),('running','succeeded'),('running','partial'),('running','failed'),
 ('cancelling','cancelled'),('cancelling','succeeded'),('cancelling','partial'),('cancelling','failed'),
 ('partial','queued'),('failed','queued');
CREATE TABLE jobs.unit_transitions (from_state text NOT NULL, to_state text NOT NULL,
  PRIMARY KEY (from_state, to_state));
INSERT INTO jobs.unit_transitions VALUES
 ('pending','running'),('pending','cancelled'),
 ('running','pending'),('running','succeeded'),('running','failed'),('running','cancelled'),
 ('running','quarantined'),('failed','pending');

CREATE TABLE jobs.jobs (
 id uuid PRIMARY KEY,
 project_id uuid NOT NULL,
 plan_id uuid NOT NULL,
 plan_version text NOT NULL CHECK (length(plan_version) > 0),
 execution_mode text NOT NULL CHECK (execution_mode IN ('direct','worker')),
 state text NOT NULL CHECK (state IN ('queued','running','cancelling','cancelled','succeeded','partial','failed')),
 cancel_requested boolean NOT NULL DEFAULT false,
 progress numeric(7,6) NOT NULL DEFAULT 0 CHECK (progress >= 0 AND progress <= 1),
 revision integer NOT NULL CHECK (revision >= 1),
 created_by uuid NOT NULL,
 created_at timestamptz NOT NULL,
 updated_at timestamptz NOT NULL,
 CHECK (progress < 1 OR state IN ('succeeded','partial','failed','cancelled'))
);
CREATE INDEX jobs_by_project ON jobs.jobs (project_id, created_at, id);

CREATE TABLE jobs.work_units (
 id uuid PRIMARY KEY,
 job_id uuid NOT NULL REFERENCES jobs.jobs(id),
 position integer NOT NULL CHECK (position >= 0),
 kind text NOT NULL CHECK (length(kind) > 0),
 payload_ref text NOT NULL CHECK (length(payload_ref) > 0),
 resource_class text NOT NULL CHECK (resource_class IN ('interactive','standard','batch','gpu')),
 state text NOT NULL CHECK (state IN ('pending','running','succeeded','failed','cancelled','quarantined')),
 attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
 failure_code text,
 revision integer NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL,
 updated_at timestamptz NOT NULL,
 UNIQUE (job_id, position)
);
CREATE INDEX work_units_open ON jobs.work_units (job_id) WHERE state IN ('pending','running');

CREATE TABLE jobs.job_events (
 id uuid PRIMARY KEY,
 job_id uuid NOT NULL REFERENCES jobs.jobs(id),
 sequence integer NOT NULL CHECK (sequence >= 1),
 type text NOT NULL CHECK (length(type) > 0),
 payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
 occurred_at timestamptz NOT NULL,
 UNIQUE (job_id, sequence)
);

CREATE TABLE jobs.outbox (
 id uuid PRIMARY KEY,
 kind text NOT NULL CHECK (length(kind) > 0),
 aggregate_id uuid NOT NULL,
 payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
 payload_version text NOT NULL,
 created_at timestamptz NOT NULL,
 published_at timestamptz
);
CREATE INDEX outbox_unpublished ON jobs.outbox (created_at, id) WHERE published_at IS NULL;

CREATE TABLE jobs.requests (
 operation text NOT NULL,
 principal_id uuid NOT NULL,
 key_hash text NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
 payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
 outcome_id uuid NOT NULL,
 created_at timestamptz NOT NULL,
 PRIMARY KEY (operation, principal_id, key_hash)
);

CREATE FUNCTION jobs.guard_job() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.id <> OLD.id OR NEW.project_id <> OLD.project_id OR NEW.plan_id <> OLD.plan_id
    OR NEW.plan_version <> OLD.plan_version OR NEW.execution_mode <> OLD.execution_mode
    OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at THEN
  RAISE EXCEPTION 'immutable job identity' USING ERRCODE = '23514';
 END IF;
 IF NEW.revision <> OLD.revision + 1 THEN
  RAISE EXCEPTION 'revision must advance by one' USING ERRCODE = '23514';
 END IF;
 IF NEW.state <> OLD.state AND NOT EXISTS (SELECT 1 FROM jobs.job_transitions
    WHERE from_state = OLD.state AND to_state = NEW.state) THEN
  RAISE EXCEPTION 'job transition % -> % not allowed', OLD.state, NEW.state USING ERRCODE = '23514';
 END IF;
 -- Progress only moves back when an explicit resume reopens failed work.
 IF NEW.progress < OLD.progress AND NOT (OLD.state IN ('partial','failed') AND NEW.state = 'queued') THEN
  RAISE EXCEPTION 'progress is monotonic' USING ERRCODE = '23514';
 END IF;
 IF OLD.cancel_requested AND NOT NEW.cancel_requested THEN
  RAISE EXCEPTION 'cancellation cannot be withdrawn' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_job BEFORE UPDATE ON jobs.jobs FOR EACH ROW EXECUTE FUNCTION jobs.guard_job();

CREATE FUNCTION jobs.guard_unit() RETURNS trigger LANGUAGE plpgsql AS $$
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
 RETURN NEW;
END $$;
CREATE TRIGGER guard_unit BEFORE UPDATE ON jobs.work_units FOR EACH ROW EXECUTE FUNCTION jobs.guard_unit();

CREATE FUNCTION jobs.guard_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.sequence <> COALESCE((SELECT max(sequence) FROM jobs.job_events WHERE job_id = NEW.job_id), 0) + 1 THEN
  RAISE EXCEPTION 'job event sequence must be gapless' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_event BEFORE INSERT ON jobs.job_events FOR EACH ROW EXECUTE FUNCTION jobs.guard_event();

CREATE FUNCTION jobs.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'append-only' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER job_events_append_only BEFORE UPDATE OR DELETE ON jobs.job_events
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();
CREATE TRIGGER requests_append_only BEFORE UPDATE OR DELETE ON jobs.requests
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();
CREATE TRIGGER transitions_append_only BEFORE UPDATE OR DELETE ON jobs.job_transitions
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();
CREATE TRIGGER unit_transitions_append_only BEFORE UPDATE OR DELETE ON jobs.unit_transitions
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

CREATE FUNCTION jobs.guard_outbox() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.published_at IS NOT NULL OR NEW.published_at IS NULL
    OR (NEW.id, NEW.kind, NEW.aggregate_id, NEW.payload, NEW.payload_version, NEW.created_at)
       IS DISTINCT FROM (OLD.id, OLD.kind, OLD.aggregate_id, OLD.payload, OLD.payload_version, OLD.created_at) THEN
  RAISE EXCEPTION 'outbox rows only gain published_at once' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_outbox BEFORE UPDATE OR DELETE ON jobs.outbox
FOR EACH ROW EXECUTE FUNCTION jobs.guard_outbox();

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
