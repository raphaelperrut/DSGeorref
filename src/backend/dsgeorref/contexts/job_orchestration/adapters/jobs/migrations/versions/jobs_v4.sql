-- BC-010 jobs schema v4 (EPIC-018 Lote 1): a batch is a job of items (one per image),
-- each item a chain of stages (its work units). The item state is derived from its
-- stages in the same transaction; reconcile checks the derivation (item_state).
-- Existing jobs are backfilled with one item per unit, so their behavior is unchanged.

CREATE TABLE jobs.item_transitions (from_state text NOT NULL, to_state text NOT NULL,
  PRIMARY KEY (from_state, to_state));
INSERT INTO jobs.item_transitions VALUES
 ('pending','running'),('pending','cancelled'),
 ('running','succeeded'),('running','failed'),('running','cancelled'),
 ('failed','running');
CREATE TRIGGER item_transitions_append_only BEFORE UPDATE OR DELETE ON jobs.item_transitions
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

-- A later stage waits blocked, never offered, until the stage before it succeeds.
INSERT INTO jobs.unit_transitions VALUES ('blocked','pending'),('blocked','cancelled');

CREATE TABLE jobs.items (
 id uuid PRIMARY KEY,
 job_id uuid NOT NULL REFERENCES jobs.jobs(id),
 position integer NOT NULL CHECK (position >= 0),
 key text NOT NULL CHECK (length(key) BETWEEN 1 AND 256),
 state text NOT NULL CHECK (state IN ('pending','running','succeeded','failed','cancelled')),
 failure_code text,
 result_ref text,
 revision integer NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL,
 updated_at timestamptz NOT NULL,
 UNIQUE (job_id, position),
 UNIQUE (job_id, key),
 CONSTRAINT items_failure_only_when_failed CHECK (failure_code IS NULL OR state = 'failed'),
 CONSTRAINT items_result_only_on_success
   CHECK (result_ref IS NULL OR (state = 'succeeded' AND length(result_ref) BETWEEN 1 AND 1024))
);
CREATE INDEX items_open ON jobs.items (job_id, position) WHERE state IN ('pending','running');

CREATE FUNCTION jobs.guard_item() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.id <> OLD.id OR NEW.job_id <> OLD.job_id OR NEW.position <> OLD.position
    OR NEW.key <> OLD.key OR NEW.created_at <> OLD.created_at THEN
  RAISE EXCEPTION 'immutable item identity' USING ERRCODE = '23514';
 END IF;
 IF NEW.revision <> OLD.revision + 1 THEN
  RAISE EXCEPTION 'revision must advance by one' USING ERRCODE = '23514';
 END IF;
 IF NEW.state <> OLD.state AND NOT EXISTS (SELECT 1 FROM jobs.item_transitions
    WHERE from_state = OLD.state AND to_state = NEW.state) THEN
  RAISE EXCEPTION 'item transition % -> % not allowed', OLD.state, NEW.state USING ERRCODE = '23514';
 END IF;
 -- The verdict of an item is published once, with its success.
 IF NEW.result_ref IS DISTINCT FROM OLD.result_ref AND NOT (
    OLD.result_ref IS NULL AND OLD.state = 'running' AND NEW.state = 'succeeded') THEN
  RAISE EXCEPTION 'item result is published only by its success' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_item BEFORE UPDATE ON jobs.items FOR EACH ROW EXECUTE FUNCTION jobs.guard_item();
CREATE TRIGGER items_no_delete BEFORE DELETE ON jobs.items
FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

-- Backfill: one item per existing unit, in unit order, its state derived from the unit.
ALTER TABLE jobs.work_units DISABLE TRIGGER guard_unit;
ALTER TABLE jobs.work_units DISABLE TRIGGER guard_unit_run;
ALTER TABLE jobs.work_units ADD COLUMN item_id uuid REFERENCES jobs.items(id), ADD COLUMN stage integer;
INSERT INTO jobs.items (id, job_id, position, key, state, failure_code, result_ref, revision,
   created_at, updated_at)
 SELECT u.id, u.job_id, u.position, 'unit-' || u.position,
   CASE WHEN u.state = 'succeeded' THEN 'succeeded'
        WHEN u.state IN ('failed','quarantined') THEN 'failed'
        WHEN u.state = 'cancelled' THEN 'cancelled'
        WHEN u.state = 'running' OR u.attempts > 0 THEN 'running'
        ELSE 'pending' END,
   CASE WHEN u.state IN ('failed','quarantined') THEN u.failure_code END,
   CASE WHEN u.state = 'succeeded' THEN u.result_ref END,
   1, u.created_at, u.updated_at
 FROM jobs.work_units u;
UPDATE jobs.work_units SET item_id = id, stage = 0;
ALTER TABLE jobs.work_units
 ALTER COLUMN item_id SET NOT NULL,
 ALTER COLUMN stage SET NOT NULL,
 ADD CONSTRAINT work_units_stage CHECK (stage >= 0),
 ADD CONSTRAINT work_units_item_stage UNIQUE (item_id, stage),
 DROP CONSTRAINT work_units_state_check,
 ADD CONSTRAINT work_units_state_check
   CHECK (state IN ('blocked','pending','running','succeeded','failed','cancelled','quarantined'));
ALTER TABLE jobs.work_units ENABLE TRIGGER guard_unit;
ALTER TABLE jobs.work_units ENABLE TRIGGER guard_unit_run;
CREATE INDEX work_units_by_item ON jobs.work_units (item_id, stage);

-- A unit stays in its item and stage; the item belongs to the same job.
CREATE FUNCTION jobs.guard_unit_item() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'UPDATE' AND (NEW.item_id <> OLD.item_id OR NEW.stage <> OLD.stage) THEN
  RAISE EXCEPTION 'a work unit stays in its item and stage' USING ERRCODE = '23514';
 END IF;
 IF TG_OP = 'INSERT' AND NOT EXISTS (SELECT 1 FROM jobs.items i
    WHERE i.id = NEW.item_id AND i.job_id = NEW.job_id) THEN
  RAISE EXCEPTION 'a work unit belongs to an item of its job' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_unit_item BEFORE INSERT OR UPDATE ON jobs.work_units
FOR EACH ROW EXECUTE FUNCTION jobs.guard_unit_item();

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
