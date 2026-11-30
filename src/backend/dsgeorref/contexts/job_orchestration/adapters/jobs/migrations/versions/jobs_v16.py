"""BC-010 jobs schema v16: scheduler snapshots (EPIC-104 Lote 1, REQ-SRP-001).

The downgrade refuses while any snapshot exists: they are the evidence a replay reads.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v16"
down_revision = "jobs_v15"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v16.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.scheduler_decisions) THEN
        RAISE EXCEPTION 'scheduler snapshots exist; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.scheduler_decisions")
    op.execute("DROP FUNCTION jobs.guard_scheduler_decision()")
