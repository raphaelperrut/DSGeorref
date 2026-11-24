"""BC-010 jobs schema v3: attempt spec, retry budget, containment, results, checkpoints.

EPIC-016 Lote 1 (#194, #195).
"""

from pathlib import Path

from alembic import op

revision = "jobs_v3"
down_revision = "jobs_v2"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v3.sql")
GUARD_V2 = Path(__file__).with_name("jobs_v2.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.checkpoints)
         OR EXISTS (SELECT FROM jobs.work_units WHERE result_ref IS NOT NULL) THEN
        RAISE EXCEPTION 'checkpoints or results exist; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.checkpoints")
    op.execute("DROP FUNCTION jobs.guard_checkpoint()")
    op.execute("DROP TRIGGER guard_cancel_time ON jobs.jobs")
    op.execute("DROP FUNCTION jobs.guard_cancel_time()")
    op.execute("DROP INDEX jobs.jobs_cancel_pending")
    op.execute("DROP TRIGGER set_attempt_spec ON jobs.attempts")
    op.execute("DROP FUNCTION jobs.set_attempt_spec()")
    op.execute("DROP TRIGGER guard_unit_run ON jobs.work_units")
    op.execute("DROP FUNCTION jobs.guard_unit_run()")
    op.execute("DROP TRIGGER set_unit_spec ON jobs.work_units")
    op.execute("DROP FUNCTION jobs.set_unit_spec()")
    # The v2 attempt guard, without the spec column.
    v2 = GUARD_V2.read_text(encoding="utf-8")
    body = v2[
        v2.index("CREATE FUNCTION jobs.guard_attempt()") : v2.index("CREATE TRIGGER guard_attempt")
    ]
    op.execute(body.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute("ALTER TABLE jobs.attempts DROP COLUMN spec_digest")
    op.execute(
        "ALTER TABLE jobs.work_units DROP COLUMN spec_digest, DROP COLUMN retry_base, "
        "DROP COLUMN result_ref"
    )
    op.execute("ALTER TABLE jobs.jobs DROP COLUMN cancel_requested_at")
    op.execute("DROP FUNCTION jobs.unit_spec_digest(uuid, text, text, text)")
