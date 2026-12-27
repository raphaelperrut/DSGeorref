"""BC-010 jobs schema v17: the queue of lots (EPIC-113 Lote 3, ADR-081).

The downgrade refuses while any lot exists: the row is what says where its delivery is.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v17"
down_revision = "jobs_v16"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v17.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.lots) THEN
        RAISE EXCEPTION 'lots exist; downgrade would lose them' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.lot_requests, jobs.lots")
    op.execute("DROP SEQUENCE jobs.lot_arrival")
    op.execute("DROP FUNCTION jobs.guard_lot()")
