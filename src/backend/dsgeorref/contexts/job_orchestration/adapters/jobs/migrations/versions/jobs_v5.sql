-- BC-010 jobs schema v5 (EPIC-018 Lote 2): admission window, pause and per-item cancel.
-- A batch admits at most items_in_flight items at once; the rest wait, every stage
-- blocked, until an admitted item ends (REQ-BEX-002/008, REQ-SCH-002). Existing jobs are
-- backfilled with a window as large as their item count, so nothing of theirs waits.

ALTER TABLE jobs.jobs DISABLE TRIGGER guard_job;
ALTER TABLE jobs.jobs
 ADD COLUMN items_in_flight integer,
 ADD COLUMN paused boolean NOT NULL DEFAULT false,
 ADD COLUMN paused_at timestamptz;
UPDATE jobs.jobs j SET items_in_flight = GREATEST(1, (SELECT count(*) FROM jobs.items i WHERE i.job_id = j.id));
ALTER TABLE jobs.jobs
 ALTER COLUMN items_in_flight SET NOT NULL,
 ADD CONSTRAINT jobs_items_in_flight CHECK (items_in_flight >= 1),
 ADD CONSTRAINT jobs_paused_at CHECK (paused = (paused_at IS NOT NULL));
ALTER TABLE jobs.jobs ENABLE TRIGGER guard_job;

-- The window is fixed at creation; a pause starts and ends only while the job is open.
CREATE FUNCTION jobs.guard_job_batch() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.items_in_flight <> OLD.items_in_flight THEN
  RAISE EXCEPTION 'the admission window is fixed at creation' USING ERRCODE = '23514';
 END IF;
 IF NEW.paused <> OLD.paused AND OLD.state NOT IN ('queued','running') THEN
  RAISE EXCEPTION 'only an open job is paused or unpaused' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_job_batch BEFORE UPDATE ON jobs.jobs
FOR EACH ROW EXECUTE FUNCTION jobs.guard_job_batch();

ALTER TABLE jobs.items DISABLE TRIGGER guard_item;
ALTER TABLE jobs.items ADD COLUMN admitted_at timestamptz, ADD COLUMN cancel_requested_at timestamptz;
UPDATE jobs.items SET admitted_at = created_at;
ALTER TABLE jobs.items
 ADD CONSTRAINT items_wait_until_admitted
   CHECK (admitted_at IS NOT NULL OR state IN ('pending','cancelled'));
ALTER TABLE jobs.items ENABLE TRIGGER guard_item;

-- An item is admitted once and its cancellation is requested once; neither is withdrawn.
CREATE FUNCTION jobs.guard_item_batch() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.admitted_at IS NOT NULL AND NEW.admitted_at IS DISTINCT FROM OLD.admitted_at THEN
  RAISE EXCEPTION 'an item is admitted once' USING ERRCODE = '23514';
 END IF;
 IF OLD.cancel_requested_at IS NOT NULL
    AND NEW.cancel_requested_at IS DISTINCT FROM OLD.cancel_requested_at THEN
  RAISE EXCEPTION 'item cancellation cannot be withdrawn' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_item_batch BEFORE UPDATE ON jobs.items
FOR EACH ROW EXECUTE FUNCTION jobs.guard_item_batch();
CREATE INDEX items_waiting ON jobs.items (job_id, position)
 WHERE admitted_at IS NULL AND state = 'pending';

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
