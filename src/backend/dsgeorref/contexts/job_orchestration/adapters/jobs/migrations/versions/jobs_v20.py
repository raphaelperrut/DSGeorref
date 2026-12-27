"""BC-010 jobs schema v20: the decisions of the review of a lot (EPIC-035, ADR-086).

The downgrade refuses while there is one: nobody could say again who decided what.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v20"
down_revision = "jobs_v19"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v20.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.lot_reviews) THEN
        RAISE EXCEPTION 'decisions of a review exist; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.lot_reviews")
    op.execute("DROP FUNCTION jobs.guard_lot_review()")
