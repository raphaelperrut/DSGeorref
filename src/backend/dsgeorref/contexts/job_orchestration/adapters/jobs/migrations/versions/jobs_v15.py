"""BC-010 jobs schema v15: the lifecycle of checkpoints (EPIC-066 Lote 3).

The downgrade refuses while any checkpoint was released or any restore found one released:
dropping that would make released checkpoints reusable again. Otherwise it drops the table
and restores the v14 guard and outcomes.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v15"
down_revision = "jobs_v14"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v15.sql")
V14 = Path(__file__).with_name("jobs_v14.sql")
V14_OUTCOMES = "'reused', 'none', 'incompatible', 'digest_mismatch', 'unverified'"


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.checkpoint_releases)
         OR EXISTS (SELECT FROM jobs.checkpoint_decisions WHERE outcome = 'released') THEN
        RAISE EXCEPTION 'released checkpoints exist; downgrade would make them reusable'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.checkpoint_releases")
    op.execute(
        "ALTER TABLE jobs.checkpoint_decisions DROP CONSTRAINT checkpoint_decisions_outcome_check,"
        f" ADD CONSTRAINT checkpoint_decisions_outcome_check CHECK (outcome IN ({V14_OUTCOMES}))"
    )
    v14 = V14.read_text(encoding="utf-8")
    start = v14.index("CREATE FUNCTION jobs.guard_checkpoint_decision()")
    guard = v14[start : v14.index("END $$;", start) + len("END $$")]
    op.execute(guard.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
