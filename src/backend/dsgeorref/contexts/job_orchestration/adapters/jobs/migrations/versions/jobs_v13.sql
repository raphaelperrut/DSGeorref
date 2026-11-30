-- BC-010 jobs schema v13 (EPIC-066 Lote 1, ADR-038): checkpoint compatibility manifests.
-- A checkpoint stores the canonical text of the manifest its writer declared and the
-- SHA-256 of its content. The compatibility digest is the SHA-256 of that text, checked
-- here, so a row cannot claim a compatibility it does not declare. Rows written before v13
-- keep both columns null and are never reused (LATEST_CHECKPOINT).

ALTER TABLE jobs.checkpoints
 ADD COLUMN manifest text,
 ADD COLUMN content_digest text;
ALTER TABLE jobs.checkpoints
 ADD CONSTRAINT checkpoints_manifest_pair CHECK ((manifest IS NULL) = (content_digest IS NULL)),
 ADD CONSTRAINT checkpoints_content_digest
  CHECK (content_digest IS NULL OR content_digest ~ '^[0-9a-f]{64}$'),
 ADD CONSTRAINT checkpoints_manifest_text CHECK (manifest IS NULL OR (
  length(manifest) BETWEEN 2 AND 65536 AND manifest ~ '^[ -~]+$'
  AND jsonb_typeof(manifest::jsonb) = 'object')),
 ADD CONSTRAINT checkpoints_manifest_digest CHECK (manifest IS NULL OR
  compat_digest = encode(sha256(convert_to(manifest, 'UTF8')), 'hex'));

-- From v13 on, every new checkpoint declares its manifest.
CREATE OR REPLACE FUNCTION jobs.guard_checkpoint() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM jobs.attempts a WHERE a.id = NEW.attempt_id
    AND a.work_unit_id = NEW.work_unit_id AND a.state = 'running' AND a.spec_digest = NEW.spec_digest) THEN
  RAISE EXCEPTION 'a checkpoint belongs to the running attempt of the same spec' USING ERRCODE = '23514';
 END IF;
 IF NEW.manifest IS NULL THEN
  RAISE EXCEPTION 'a checkpoint declares its compatibility manifest' USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
