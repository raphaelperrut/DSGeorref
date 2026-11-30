"""BC-010 jobs schema v14: evidence of every checkpoint restore (EPIC-066 Lote 2).

The downgrade refuses while any decision exists: dropping them would erase the evidence
of why a checkpoint was reused or refused.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v14"
down_revision = "jobs_v13"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v14.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.checkpoint_decisions) THEN
        RAISE EXCEPTION 'checkpoint decisions exist; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.checkpoint_decisions")
    op.execute("DROP FUNCTION jobs.guard_checkpoint_decision()")
