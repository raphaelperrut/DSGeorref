"""BC-003 workspace schema v4: a project can be deleted (EPIC-113 Lote 6, ADR-084). The row stays,
with who did it; nothing of a deleted project is ever shown or changed again."""

from alembic import op

revision = "workspace_deleted_v4"
down_revision = "workspace_screens_v3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""ALTER TABLE workspace.projects
      ADD COLUMN deleted_at timestamptz, ADD COLUMN deleted_by uuid,
      ADD CONSTRAINT projects_deleted CHECK ((deleted_at IS NULL) = (deleted_by IS NULL))""")
    op.execute("""CREATE FUNCTION workspace.guard_deleted_project() RETURNS trigger
      LANGUAGE plpgsql AS $$ BEGIN
        RAISE EXCEPTION 'a deleted project never changes' USING ERRCODE='23514';
      END $$""")
    op.execute("""CREATE TRIGGER projects_deleted_guard BEFORE UPDATE ON workspace.projects
      FOR EACH ROW WHEN (OLD.deleted_at IS NOT NULL)
      EXECUTE FUNCTION workspace.guard_deleted_project()""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM workspace.projects WHERE deleted_at IS NOT NULL) THEN
        RAISE EXCEPTION 'deleted projects exist; downgrade would bring them back'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TRIGGER projects_deleted_guard ON workspace.projects")
    op.execute("DROP FUNCTION workspace.guard_deleted_project()")
    op.execute("ALTER TABLE workspace.projects DROP COLUMN deleted_at, DROP COLUMN deleted_by")
