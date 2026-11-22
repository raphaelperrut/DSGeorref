-- BC-003 workspace schema v1 (STORY-0057). Owner: BC-003. No cross-context foreign keys.
CREATE TABLE workspace.projects (
 id uuid PRIMARY KEY, name text NOT NULL CHECK (length(name) BETWEEN 1 AND 160),
 description text CHECK (description IS NULL OR length(description) <= 2000),
 revision bigint NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
 CHECK (updated_at >= created_at)
);
CREATE TABLE workspace.workspace_roots (
 id uuid PRIMARY KEY, name text NOT NULL UNIQUE CHECK (length(name) > 0),
 host_path text NOT NULL UNIQUE CHECK (host_path ~ '^/' AND host_path !~ '(^|/)\.\.(/|$)'),
 read_only boolean NOT NULL, capabilities text[] NOT NULL DEFAULT '{}',
 revision bigint NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL
);
-- Content-addressed objects: the hash is the identity and the locator is derived from it.
CREATE TABLE workspace.objects (
 sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
 size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
 locator text GENERATED ALWAYS AS
   ('objects/' || substr(sha256, 1, 2) || '/' || substr(sha256, 3, 2) || '/' || sha256) STORED,
 created_at timestamptz NOT NULL
);
CREATE TABLE workspace.assets (
 id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES workspace.projects(id),
 root_id uuid NOT NULL REFERENCES workspace.workspace_roots(id),
 source_entry_id text NOT NULL CHECK (source_entry_id ~ '^[A-Za-z0-9_-]+$'),
 display_name text NOT NULL CHECK (length(display_name) > 0),
 sha256 text NOT NULL REFERENCES workspace.objects(sha256),
 state text NOT NULL CHECK (state IN ('ingesting','ready','rejected')),
 retention text NOT NULL CHECK (retention IN ('project','pinned')),
 extensions jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(extensions) = 'object'),
 extensions_version text NOT NULL DEFAULT '1',
 revision bigint NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
 UNIQUE (project_id, root_id, source_entry_id, sha256), UNIQUE (id, project_id)
);
CREATE INDEX assets_catalog ON workspace.assets (project_id, created_at, id);
CREATE INDEX assets_by_name ON workspace.assets (project_id, (lower(display_name) COLLATE "C"), id);
CREATE INDEX assets_by_hash ON workspace.assets (sha256);
CREATE TABLE workspace.artifact_sets (
 id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES workspace.projects(id),
 state text NOT NULL CHECK (state IN ('staging','published','failed')),
 manifest_sha256 text CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
 retention text NOT NULL CHECK (retention IN ('project','pinned')),
 revision bigint NOT NULL CHECK (revision >= 1),
 created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL, published_at timestamptz,
 CHECK ((state = 'published') = (manifest_sha256 IS NOT NULL AND published_at IS NOT NULL)),
 UNIQUE (id, project_id)
);
CREATE TABLE workspace.artifact_items (
 artifact_set_id uuid NOT NULL, project_id uuid NOT NULL,
 name text NOT NULL CHECK (length(name) > 0 AND name !~ '^/' AND name !~ '(^|/)\.\.(/|$)'
   AND strpos(name, E'\\') = 0),
 media_type text NOT NULL CHECK (length(media_type) >= 3),
 sha256 text NOT NULL REFERENCES workspace.objects(sha256),
 PRIMARY KEY (artifact_set_id, name),
 FOREIGN KEY (artifact_set_id, project_id) REFERENCES workspace.artifact_sets(id, project_id)
);
-- Lineage: an artifact set derives from assets or other sets of the same project.
CREATE TABLE workspace.lineage_edges (
 project_id uuid NOT NULL REFERENCES workspace.projects(id),
 child_set_id uuid NOT NULL, parent_kind text NOT NULL CHECK (parent_kind IN ('asset','artifact_set')),
 parent_id uuid NOT NULL, relation text NOT NULL CHECK (length(relation) > 0),
 PRIMARY KEY (child_set_id, parent_kind, parent_id),
 FOREIGN KEY (child_set_id, project_id) REFERENCES workspace.artifact_sets(id, project_id),
 CHECK (NOT (parent_kind = 'artifact_set' AND parent_id = child_set_id))
);
CREATE TABLE workspace.outbox (
 id uuid PRIMARY KEY, kind text NOT NULL CHECK (length(kind) > 0),
 aggregate_id uuid NOT NULL, payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
 payload_version text NOT NULL, created_at timestamptz NOT NULL, published_at timestamptz
);
CREATE INDEX outbox_pending ON workspace.outbox (created_at) WHERE published_at IS NULL;

-- Optimistic concurrency: identity is immutable and each update advances revision by one.
CREATE FUNCTION workspace.guard_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.id <> OLD.id OR NEW.created_at <> OLD.created_at OR NEW.revision <> OLD.revision + 1
    OR NEW.updated_at < OLD.updated_at THEN
  RAISE EXCEPTION 'stale or identity-changing update' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER projects_revision BEFORE UPDATE ON workspace.projects
 FOR EACH ROW EXECUTE FUNCTION workspace.guard_revision();
CREATE TRIGGER roots_revision BEFORE UPDATE ON workspace.workspace_roots
 FOR EACH ROW EXECUTE FUNCTION workspace.guard_revision();
CREATE FUNCTION workspace.guard_asset() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'assets are retired, not deleted' USING ERRCODE='23514';
 END IF;
 IF (to_jsonb(NEW) - 'state' - 'revision' - 'updated_at' - 'extensions' - 'extensions_version')
    <> (to_jsonb(OLD) - 'state' - 'revision' - 'updated_at' - 'extensions' - 'extensions_version')
    OR NEW.revision <> OLD.revision + 1
    OR (NEW.state <> OLD.state AND NOT (OLD.state = 'ingesting' AND NEW.state IN ('ready','rejected')))
    OR (NEW.state = OLD.state AND OLD.state <> 'ingesting') THEN
  RAISE EXCEPTION 'asset transition not allowed' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER assets_guard BEFORE UPDATE OR DELETE ON workspace.assets
 FOR EACH ROW EXECUTE FUNCTION workspace.guard_asset();
CREATE FUNCTION workspace.guard_artifact_set() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' OR OLD.state <> 'staging' OR NEW.state NOT IN ('published','failed')
    OR NEW.revision <> OLD.revision + 1
    OR (to_jsonb(NEW) - 'state' - 'revision' - 'updated_at' - 'manifest_sha256' - 'published_at')
       <> (to_jsonb(OLD) - 'state' - 'revision' - 'updated_at' - 'manifest_sha256' - 'published_at') THEN
  RAISE EXCEPTION 'artifact set is immutable after staging' USING ERRCODE='23514';
 END IF;
 IF NEW.state = 'published' AND NOT EXISTS
    (SELECT FROM workspace.artifact_items WHERE artifact_set_id = NEW.id) THEN
  RAISE EXCEPTION 'an empty artifact set cannot be published' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER artifact_sets_guard BEFORE UPDATE OR DELETE ON workspace.artifact_sets
 FOR EACH ROW EXECUTE FUNCTION workspace.guard_artifact_set();
CREATE FUNCTION workspace.guard_artifact_item() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid := COALESCE(NEW.artifact_set_id, OLD.artifact_set_id);
BEGIN
 IF TG_OP <> 'INSERT' OR (SELECT state FROM workspace.artifact_sets WHERE id = target FOR SHARE)
    <> 'staging' THEN
  RAISE EXCEPTION 'artifact items are append-only while staging' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER artifact_items_guard BEFORE INSERT OR UPDATE OR DELETE ON workspace.artifact_items
 FOR EACH ROW EXECUTE FUNCTION workspace.guard_artifact_item();
CREATE FUNCTION workspace.guard_lineage() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP <> 'INSERT' OR (SELECT state FROM workspace.artifact_sets WHERE id = NEW.child_set_id
    FOR SHARE) <> 'staging' THEN
  RAISE EXCEPTION 'lineage is recorded only while the child is staging' USING ERRCODE='23514';
 END IF;
 IF NEW.parent_kind = 'asset' AND NOT EXISTS (SELECT FROM workspace.assets
    WHERE id = NEW.parent_id AND project_id = NEW.project_id AND state = 'ready') THEN
  RAISE EXCEPTION 'lineage parent must be a ready asset of the same project' USING ERRCODE='23514';
 END IF;
 IF NEW.parent_kind = 'artifact_set' AND NOT EXISTS (SELECT FROM workspace.artifact_sets
    WHERE id = NEW.parent_id AND project_id = NEW.project_id AND state = 'published') THEN
  RAISE EXCEPTION 'lineage parent must be a published set of the same project' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER lineage_guard BEFORE INSERT OR UPDATE OR DELETE ON workspace.lineage_edges
 FOR EACH ROW EXECUTE FUNCTION workspace.guard_lineage();
CREATE FUNCTION workspace.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'append-only record' USING ERRCODE='23514';
END $$;
CREATE TRIGGER objects_append_only BEFORE UPDATE OR DELETE ON workspace.objects
 FOR EACH ROW EXECUTE FUNCTION workspace.append_only();
REVOKE ALL ON ALL TABLES IN SCHEMA workspace FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA workspace FROM PUBLIC;
