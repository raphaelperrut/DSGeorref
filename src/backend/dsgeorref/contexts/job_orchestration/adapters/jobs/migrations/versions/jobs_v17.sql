-- BC-010 jobs schema v17 (EPIC-113 Lote 3, ADR-081): the queue of lots.
-- One row per lot of photos, run by the scripts of infra/lots. One lot runs at a time in the
-- whole server and the others wait in order of arrival; nobody jumps the queue.

CREATE SEQUENCE jobs.lot_arrival;
CREATE TABLE jobs.lots (
 id uuid PRIMARY KEY,
 project_id uuid NOT NULL,
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
 photos_path text NOT NULL CHECK (length(photos_path) > 0),
 photos integer NOT NULL CHECK (photos >= 2),
 gsd_m double precision NOT NULL CHECK (gsd_m > 0),
 decade integer NOT NULL CHECK (decade % 10 = 0),
 photo_type text NOT NULL CHECK (photo_type IN ('ast10', 'other')),
 created_by uuid NOT NULL,
 created_at timestamptz NOT NULL,
 state text NOT NULL CHECK (state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
 arrival bigint NOT NULL UNIQUE,
 output_path text,
 cancel_requested boolean NOT NULL DEFAULT false,
 process_id integer,
 progress jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(progress) = 'object'),
 stages jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(stages) = 'array'),
 positioned integer CHECK (positioned >= 0),
 delivered integer CHECK (delivered >= 0),
 failure_code text CHECK (failure_code ~ '^[a-z_]{1,64}$'),
 failure_text text CHECK (length(failure_text) <= 500),
 started_at timestamptz,
 finished_at timestamptz,
 updated_at timestamptz NOT NULL,
 revision bigint NOT NULL CHECK (revision > 0),
 CONSTRAINT lots_failure CHECK ((state = 'failed') = (failure_code IS NOT NULL)),
 CONSTRAINT lots_running CHECK (state <> 'running' OR started_at IS NOT NULL),
 CONSTRAINT lots_finished CHECK (
  (state IN ('succeeded', 'failed', 'cancelled')) = (finished_at IS NOT NULL)),
 UNIQUE (project_id, name)
);
CREATE UNIQUE INDEX one_running_lot ON jobs.lots ((true)) WHERE state = 'running';
CREATE UNIQUE INDEX lots_output ON jobs.lots (output_path) WHERE output_path IS NOT NULL;
CREATE INDEX lots_queue ON jobs.lots (arrival) WHERE state IN ('queued', 'running');

CREATE FUNCTION jobs.guard_lot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.revision <> OLD.revision + 1 OR
    (NEW.id, NEW.project_id, NEW.photos_path, NEW.photos, NEW.gsd_m, NEW.decade, NEW.photo_type,
     NEW.created_by, NEW.created_at) IS DISTINCT FROM
    (OLD.id, OLD.project_id, OLD.photos_path, OLD.photos, OLD.gsd_m, OLD.decade, OLD.photo_type,
     OLD.created_by, OLD.created_at) THEN
  RAISE EXCEPTION 'what a lot is never changes' USING ERRCODE = '23514';
 END IF;
 IF NEW.state <> OLD.state AND NOT (
    (OLD.state = 'queued' AND NEW.state IN ('running', 'cancelled')) OR
    (OLD.state = 'running' AND NEW.state IN ('queued', 'succeeded', 'failed', 'cancelled')) OR
    (OLD.state IN ('failed', 'cancelled') AND NEW.state = 'queued')) THEN
  RAISE EXCEPTION 'lot transition not allowed' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_lot BEFORE UPDATE ON jobs.lots
FOR EACH ROW EXECUTE FUNCTION jobs.guard_lot();

CREATE TABLE jobs.lot_requests (
 operation text NOT NULL,
 actor uuid NOT NULL,
 key_hash text NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
 payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
 lot_id uuid NOT NULL REFERENCES jobs.lots(id),
 PRIMARY KEY (operation, actor, key_hash)
);
REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
