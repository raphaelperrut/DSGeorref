-- BC-014 operations schema v1: append-only hardware preflight evidence (EPIC-082).
-- Snapshots are re-captured on demand, so this schema is not part of backup sets.
CREATE TABLE operations.hardware_snapshots (
 id uuid PRIMARY KEY,
 recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 captured_at timestamptz NOT NULL,
 profiles_version text NOT NULL CHECK (length(profiles_version) > 0),
 resources jsonb NOT NULL CHECK (jsonb_typeof(resources) = 'object'
   AND resources ? 'capturedAt' AND resources ? 'cpu' AND resources ? 'memory' AND resources ? 'disk'),
 eligibility jsonb NOT NULL CHECK (jsonb_typeof(eligibility) = 'array' AND jsonb_array_length(eligibility) > 0),
 baseline_available boolean NOT NULL
);
CREATE INDEX hardware_snapshots_recent ON operations.hardware_snapshots (recorded_at DESC, id DESC);
CREATE FUNCTION operations.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'append-only evidence' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER hardware_snapshots_append_only BEFORE UPDATE OR DELETE ON operations.hardware_snapshots
FOR EACH ROW EXECUTE FUNCTION operations.append_only();
REVOKE ALL ON ALL TABLES IN SCHEMA operations FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA operations FROM PUBLIC;
