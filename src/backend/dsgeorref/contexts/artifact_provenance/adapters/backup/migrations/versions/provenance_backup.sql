-- BC-013 provenance schema v1 (STORY-0063). Owner: BC-013. No cross-context foreign keys.
CREATE TABLE provenance.backup_sets (
 id uuid PRIMARY KEY, label text CHECK (label IS NULL OR length(label) <= 160),
 classes text[] NOT NULL CHECK (cardinality(classes) > 0
   AND classes <@ ARRAY['database','workspace_objects']::text[]),
 state text NOT NULL CHECK (state IN ('queued','running','complete','failed')),
 manifest_sha256 text CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
 manifest jsonb CHECK (manifest IS NULL OR jsonb_typeof(manifest) = 'object'),
 manifest_version text, failure_reason text,
 requested_by uuid NOT NULL, revision bigint NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL, deleted_at timestamptz,
 CHECK ((state = 'complete') = (manifest_sha256 IS NOT NULL AND manifest IS NOT NULL
   AND manifest_version IS NOT NULL)),
 CHECK ((state = 'failed') = (failure_reason IS NOT NULL)),
 CHECK (deleted_at IS NULL OR state IN ('complete','failed'))
);
CREATE INDEX backup_sets_by_time ON provenance.backup_sets (created_at, id);
CREATE TABLE provenance.restore_validations (
 id uuid PRIMARY KEY, backup_set_id uuid NOT NULL REFERENCES provenance.backup_sets(id),
 target_profile text, state text NOT NULL CHECK (state IN ('queued','running','passed','failed')),
 findings text[] NOT NULL DEFAULT '{}', requested_by uuid NOT NULL,
 revision bigint NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
 CHECK (state <> 'passed' OR cardinality(findings) = 0),
 CHECK (state <> 'failed' OR cardinality(findings) > 0)
);
CREATE TABLE provenance.retention_policies (
 backup_class text PRIMARY KEY CHECK (backup_class = 'instance'),
 keep_last integer NOT NULL CHECK (keep_last >= 1),
 max_age_days integer CHECK (max_age_days IS NULL OR max_age_days >= 1),
 revision bigint NOT NULL CHECK (revision >= 1), updated_by uuid NOT NULL,
 updated_at timestamptz NOT NULL
);
CREATE TABLE provenance.retention_events (
 id uuid PRIMARY KEY, backup_set_id uuid NOT NULL REFERENCES provenance.backup_sets(id),
 action text NOT NULL CHECK (action IN ('deleted')), reason text NOT NULL,
 policy_revision bigint NOT NULL, actor_id uuid, occurred_at timestamptz NOT NULL
);
CREATE TABLE provenance.outbox (
 id uuid PRIMARY KEY, kind text NOT NULL CHECK (length(kind) > 0),
 aggregate_id uuid NOT NULL, payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
 payload_version text NOT NULL, created_at timestamptz NOT NULL, published_at timestamptz
);
CREATE INDEX provenance_outbox_pending ON provenance.outbox (created_at) WHERE published_at IS NULL;
CREATE TABLE provenance.requests (
 operation text NOT NULL, principal_id uuid NOT NULL,
 key_hash text NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
 payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
 outcome_id uuid NOT NULL, created_at timestamptz NOT NULL,
 PRIMARY KEY (operation, principal_id, key_hash)
);

CREATE FUNCTION provenance.guard_backup() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'backup sets are soft-deleted by retention only' USING ERRCODE='23514';
 END IF;
 IF NEW.revision <> OLD.revision + 1 OR NEW.id <> OLD.id OR NEW.created_at <> OLD.created_at
    OR NEW.classes <> OLD.classes OR NEW.requested_by <> OLD.requested_by
    OR NEW.label IS DISTINCT FROM OLD.label THEN
  RAISE EXCEPTION 'stale or identity-changing backup update' USING ERRCODE='23514';
 END IF;
 IF OLD.deleted_at IS NOT NULL THEN
  RAISE EXCEPTION 'deleted backup sets are immutable' USING ERRCODE='23514';
 END IF;
 IF NEW.state = OLD.state THEN
  -- Only retention may touch a terminal backup, and only to soft-delete it.
  IF NEW.deleted_at IS NULL OR OLD.state NOT IN ('complete','failed')
     OR (to_jsonb(NEW) - 'deleted_at' - 'revision' - 'updated_at')
        <> (to_jsonb(OLD) - 'deleted_at' - 'revision' - 'updated_at') THEN
   RAISE EXCEPTION 'backup update not allowed' USING ERRCODE='23514';
  END IF;
 ELSIF NOT ((OLD.state = 'queued' AND NEW.state IN ('running','failed'))
         OR (OLD.state = 'running' AND NEW.state IN ('complete','failed'))) THEN
  RAISE EXCEPTION 'backup transition not allowed' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER backup_sets_guard BEFORE UPDATE OR DELETE ON provenance.backup_sets
 FOR EACH ROW EXECUTE FUNCTION provenance.guard_backup();
CREATE FUNCTION provenance.guard_validation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR NEW.revision <> OLD.revision + 1
    OR NEW.backup_set_id <> OLD.backup_set_id OR NEW.id <> OLD.id
    OR NOT ((OLD.state = 'queued' AND NEW.state IN ('running','failed'))
         OR (OLD.state = 'running' AND NEW.state IN ('passed','failed'))) THEN
  RAISE EXCEPTION 'restore validation transition not allowed' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER restore_validations_guard BEFORE UPDATE OR DELETE ON provenance.restore_validations
 FOR EACH ROW EXECUTE FUNCTION provenance.guard_validation();
CREATE FUNCTION provenance.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'append-only record' USING ERRCODE='23514';
END $$;
CREATE TRIGGER retention_events_append_only BEFORE UPDATE OR DELETE ON provenance.retention_events
 FOR EACH ROW EXECUTE FUNCTION provenance.append_only();
CREATE TRIGGER requests_append_only BEFORE UPDATE OR DELETE ON provenance.requests
 FOR EACH ROW EXECUTE FUNCTION provenance.append_only();
REVOKE ALL ON ALL TABLES IN SCHEMA provenance FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA provenance FROM PUBLIC;
