"""BC-010 jobs schema v19: a lot can be deleted (EPIC-113 Lote 6, ADR-084).

The downgrade refuses while there is a deleted lot: it would come back to everybody's screen.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v19"
down_revision = "jobs_v18"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v19.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.lots WHERE deleted_at IS NOT NULL) THEN
        RAISE EXCEPTION 'deleted lots exist; downgrade would bring them back'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TRIGGER guard_deleted_lot ON jobs.lots")
    op.execute("DROP FUNCTION jobs.guard_deleted_lot()")
    op.execute("DROP INDEX jobs.lots_output, jobs.lots_project_name")
    op.execute("""ALTER TABLE jobs.lots DROP COLUMN deleted_at, DROP COLUMN deleted_by,
      ADD CONSTRAINT lots_project_id_name_key UNIQUE (project_id, name)""")
    op.execute("""CREATE UNIQUE INDEX lots_output ON jobs.lots (output_path)
      WHERE output_path IS NOT NULL""")
