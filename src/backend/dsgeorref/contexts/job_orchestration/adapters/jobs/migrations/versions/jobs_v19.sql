-- BC-010 jobs schema v19 (EPIC-113 Lote 6, ADR-084): a lot a person deleted. The row stays: it
-- says who deleted it, and its times still help to tell how long the next one takes.
ALTER TABLE jobs.lots
 ADD COLUMN deleted_at timestamptz,
 ADD COLUMN deleted_by uuid,
 ADD CONSTRAINT lots_deleted CHECK ((deleted_at IS NULL) = (deleted_by IS NULL)),
 ADD CONSTRAINT lots_deleted_stopped CHECK (
  deleted_at IS NULL OR state IN ('succeeded', 'failed', 'cancelled')),
 DROP CONSTRAINT lots_project_id_name_key;
CREATE UNIQUE INDEX lots_project_name ON jobs.lots (project_id, name) WHERE deleted_at IS NULL;
DROP INDEX jobs.lots_output;
CREATE UNIQUE INDEX lots_output ON jobs.lots (output_path)
 WHERE output_path IS NOT NULL AND deleted_at IS NULL;

CREATE FUNCTION jobs.guard_deleted_lot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'a deleted lot never changes' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER guard_deleted_lot BEFORE UPDATE ON jobs.lots
FOR EACH ROW WHEN (OLD.deleted_at IS NOT NULL) EXECUTE FUNCTION jobs.guard_deleted_lot();
REVOKE ALL ON FUNCTION jobs.guard_deleted_lot() FROM PUBLIC;
