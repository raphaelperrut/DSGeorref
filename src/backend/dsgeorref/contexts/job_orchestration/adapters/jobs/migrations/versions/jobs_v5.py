"""BC-010 jobs schema v5: batch admission window, pause and per-item cancellation.

EPIC-018 Lote 2. A downgrade is refused while a job is paused, an item waits for
admission or an item cancellation was requested: v4 cannot represent them.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v5"
down_revision = "jobs_v4"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v5.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.jobs WHERE paused)
         OR EXISTS (SELECT FROM jobs.items
                    WHERE admitted_at IS NULL OR cancel_requested_at IS NOT NULL) THEN
        RAISE EXCEPTION 'paused jobs, waiting or cancelled items exist; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP INDEX jobs.items_waiting")
    op.execute("DROP TRIGGER guard_item_batch ON jobs.items")
    op.execute("DROP FUNCTION jobs.guard_item_batch()")
    op.execute(
        "ALTER TABLE jobs.items DROP CONSTRAINT items_wait_until_admitted, "
        "DROP COLUMN admitted_at, DROP COLUMN cancel_requested_at"
    )
    op.execute("DROP TRIGGER guard_job_batch ON jobs.jobs")
    op.execute("DROP FUNCTION jobs.guard_job_batch()")
    op.execute(
        "ALTER TABLE jobs.jobs DROP CONSTRAINT jobs_items_in_flight, "
        "DROP CONSTRAINT jobs_paused_at, DROP COLUMN items_in_flight, "
        "DROP COLUMN paused, DROP COLUMN paused_at"
    )
