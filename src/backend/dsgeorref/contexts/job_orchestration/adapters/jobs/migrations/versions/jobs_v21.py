"""BC-010 jobs schema v21: what finished lots delivered, kept (EPIC-037, ADR-089).

The downgrade refuses while there is one: the folder it came from may not be there any more.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v21"
down_revision = "jobs_v20"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v21.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.lot_results) THEN
        RAISE EXCEPTION 'results of lots are kept; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.lot_photos")
    op.execute("DROP TABLE jobs.lot_results")
