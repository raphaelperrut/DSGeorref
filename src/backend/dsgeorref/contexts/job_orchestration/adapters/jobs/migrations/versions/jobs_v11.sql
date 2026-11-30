-- BC-010 jobs schema v11 (EPIC-068 Lote 3): project quotas and the effective priority.
-- An administrator sets a project's quota: a share cap (at most the global share) and a
-- maximum of concurrent stages; null means the global policy. Every change is appended
-- to project_quota_changes, which is never updated or deleted. Each attempt records the
-- priority its job had when the lease was taken.

CREATE TABLE jobs.project_quotas (
 project_id uuid PRIMARY KEY,
 share numeric CONSTRAINT project_quotas_share CHECK (share IS NULL OR (share > 0 AND share <= 1)),
 max_stages integer CONSTRAINT project_quotas_max_stages CHECK (max_stages IS NULL OR max_stages >= 1),
 revision bigint NOT NULL CHECK (revision >= 1),
 updated_by uuid NOT NULL,
 updated_at timestamptz NOT NULL
);

CREATE TABLE jobs.project_quota_changes (
 id uuid PRIMARY KEY,
 project_id uuid NOT NULL,
 revision bigint NOT NULL CHECK (revision >= 1),
 share_from numeric, share_to numeric,
 max_stages_from integer, max_stages_to integer,
 actor uuid NOT NULL,
 changed_at timestamptz NOT NULL,
 UNIQUE (project_id, revision)
);
CREATE TRIGGER project_quota_changes_append_only BEFORE UPDATE OR DELETE
 ON jobs.project_quota_changes FOR EACH ROW EXECUTE FUNCTION jobs.append_only();

ALTER TABLE jobs.attempts ADD COLUMN priority text
 CONSTRAINT attempts_priority CHECK (priority IS NULL OR priority IN ('low','normal','high'));

REVOKE ALL ON ALL TABLES IN SCHEMA jobs FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA jobs FROM PUBLIC;
