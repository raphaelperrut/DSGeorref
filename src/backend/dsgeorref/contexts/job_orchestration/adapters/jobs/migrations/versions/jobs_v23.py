"""BC-010 jobs schema v23: the results of the same photograph in more than one lot (EPIC-070,
ADR-092).

The downgrade refuses while there is a choice of a person: nobody else knows it. The results are
still in the folders of the lots.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v23"
down_revision = "jobs_v22"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v23.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM jobs.photo_choices) THEN"
        " RAISE EXCEPTION 'choices of people exist'; END IF; END $$"
    )
    op.execute("DROP TABLE jobs.photo_results, jobs.photo_choices")
    op.execute("DROP FUNCTION jobs.guard_photo_history()")
