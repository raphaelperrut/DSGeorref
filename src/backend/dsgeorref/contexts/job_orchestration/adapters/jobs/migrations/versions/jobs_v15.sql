-- BC-010 jobs schema v15 (EPIC-066 Lote 3, ADR-038): the lifecycle of checkpoints.
-- A checkpoint is released once, append-only, with a reason: superseded (its unit saved a
-- newer one), unit_closed (its unit succeeded or was cancelled), retention (its job stayed
-- terminal past the profile's retention) or legacy_without_manifest (written before v13).
-- A released checkpoint is never reused; BC-010 never deletes its content, which belongs to
-- BC-013: the CheckpointReleased job event tells that context it is no longer needed here.

CREATE TABLE jobs.checkpoint_releases (
 checkpoint_id uuid PRIMARY KEY REFERENCES jobs.checkpoints(id),
 reason text NOT NULL
  CHECK (reason IN ('superseded', 'unit_closed', 'retention', 'legacy_without_manifest')),
 released_at timestamptz NOT NULL
);
CREATE TRIGGER checkpoint_releases_append_only BEFORE UPDATE OR DELETE
ON jobs.checkpoint_releases FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

-- A restore may now find that the checkpoint it would reuse was released.
ALTER TABLE jobs.checkpoint_decisions DROP CONSTRAINT checkpoint_decisions_outcome_check;
ALTER TABLE jobs.checkpoint_decisions ADD CONSTRAINT checkpoint_decisions_outcome_check
 CHECK (outcome IN ('reused', 'none', 'incompatible', 'digest_mismatch', 'unverified',
   'released'));

CREATE OR REPLACE FUNCTION jobs.guard_checkpoint_decision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM jobs.attempts a WHERE a.id = NEW.attempt_id
    AND a.work_unit_id = NEW.work_unit_id AND a.state = 'running') THEN
  RAISE EXCEPTION 'a checkpoint decision belongs to the running attempt of its unit'
   USING ERRCODE = '23514';
 END IF;
 IF NEW.checkpoint_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM jobs.checkpoints c
    WHERE c.id = NEW.checkpoint_id AND c.work_unit_id = NEW.work_unit_id) THEN
  RAISE EXCEPTION 'a checkpoint decision names a checkpoint of its own unit'
   USING ERRCODE = '23514';
 END IF;
 IF NEW.outcome = 'reused' AND EXISTS (SELECT 1 FROM jobs.checkpoint_releases r
    WHERE r.checkpoint_id = NEW.checkpoint_id) THEN
  RAISE EXCEPTION 'a released checkpoint is never reused' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
