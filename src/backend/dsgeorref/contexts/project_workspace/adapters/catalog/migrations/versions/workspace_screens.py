"""BC-003 workspace schema v3: what a project already says of its photos, and folders of Windows
(EPIC-033). A project from before has no defaults: whoever makes a lot says everything."""

from alembic import op

revision = "workspace_screens_v3"
down_revision = "workspace_requests_v2"
branch_labels = None
depends_on = None

LINUX = r"host_path ~ '^/'"
WINDOWS = r"host_path ~ '^[A-Za-z]:\\'"
STAYS_IN = r"host_path !~ '(^|[/\\])\.\.([/\\]|$)'"
CONSTRAINT = "workspace_roots_host_path_check"


def upgrade() -> None:
    op.execute("""ALTER TABLE workspace.projects
      ADD COLUMN photo_type text CHECK (photo_type IN ('ast10', 'other')),
      ADD COLUMN gsd_m double precision CHECK (gsd_m BETWEEN 0.05 AND 50),
      ADD COLUMN decade integer CHECK (decade % 10 = 0),
      ADD CONSTRAINT projects_defaults CHECK (num_nonnulls(photo_type, gsd_m, decade) IN (0, 3))""")
    op.execute(f"ALTER TABLE workspace.workspace_roots DROP CONSTRAINT {CONSTRAINT}")
    op.execute(
        f"ALTER TABLE workspace.workspace_roots ADD CONSTRAINT {CONSTRAINT}"
        f" CHECK (({LINUX} OR {WINDOWS}) AND {STAYS_IN})"
    )


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM workspace.projects WHERE photo_type IS NOT NULL)
         OR EXISTS (SELECT FROM workspace.workspace_roots WHERE host_path !~ '^/') THEN
        RAISE EXCEPTION 'populated workspace requires coordinated restore' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute(f"ALTER TABLE workspace.workspace_roots DROP CONSTRAINT {CONSTRAINT}")
    op.execute(
        f"ALTER TABLE workspace.workspace_roots ADD CONSTRAINT {CONSTRAINT}"
        r" CHECK (host_path ~ '^/' AND host_path !~ '(^|/)\.\.(/|$)')"
    )
    op.execute("""ALTER TABLE workspace.projects DROP CONSTRAINT projects_defaults,
      DROP COLUMN photo_type, DROP COLUMN gsd_m, DROP COLUMN decade""")
