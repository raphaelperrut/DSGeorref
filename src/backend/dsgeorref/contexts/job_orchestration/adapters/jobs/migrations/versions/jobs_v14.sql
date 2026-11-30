-- BC-010 jobs schema v14 (EPIC-066 Lote 2, ADR-038): evidence of every checkpoint restore.
-- Each time a running attempt asks for a checkpoint, one append-only row says what
-- happened: reused, none, incompatible (with the manifest fields that differ),
-- digest_mismatch or unverified. A row belongs to the running attempt of its unit, and its
-- checkpoint, when there is one, to the same unit.

CREATE TABLE jobs.checkpoint_decisions (
 id uuid PRIMARY KEY,
 attempt_id uuid NOT NULL REFERENCES jobs.attempts(id),
 work_unit_id uuid NOT NULL REFERENCES jobs.work_units(id),
 checkpoint_id uuid REFERENCES jobs.checkpoints(id),
 compat_digest text NOT NULL CHECK (compat_digest ~ '^[0-9a-f]{64}$'),
 outcome text NOT NULL
  CHECK (outcome IN ('reused', 'none', 'incompatible', 'digest_mismatch', 'unverified')),
 mismatch text[] NOT NULL DEFAULT '{}' CHECK (cardinality(mismatch) <= 258),
 decided_at timestamptz NOT NULL,
 CONSTRAINT checkpoint_decisions_reference CHECK ((outcome = 'none') = (checkpoint_id IS NULL)),
 CONSTRAINT checkpoint_decisions_mismatch
  CHECK ((outcome = 'incompatible') = (cardinality(mismatch) > 0))
);
CREATE INDEX checkpoint_decisions_attempt ON jobs.checkpoint_decisions
 (attempt_id, decided_at DESC, id DESC);
CREATE INDEX checkpoint_decisions_checkpoint ON jobs.checkpoint_decisions (checkpoint_id);

CREATE FUNCTION jobs.guard_checkpoint_decision() RETURNS trigger LANGUAGE plpgsql AS $$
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
 RETURN NEW;
END $$;
CREATE TRIGGER guard_checkpoint_decision BEFORE INSERT ON jobs.checkpoint_decisions
FOR EACH ROW EXECUTE FUNCTION jobs.guard_checkpoint_decision();
CREATE TRIGGER checkpoint_decisions_append_only BEFORE UPDATE OR DELETE
ON jobs.checkpoint_decisions FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
