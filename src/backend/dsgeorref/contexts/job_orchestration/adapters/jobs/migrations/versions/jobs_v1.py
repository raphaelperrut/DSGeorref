"""BC-010 jobs schema v1: jobs, work units, events, outbox and idempotency (EPIC-014)."""

from pathlib import Path

from alembic import op

revision = "jobs_v1"
down_revision = None
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v1.sql")
TABLES = (
    "requests",
    "outbox",
    "job_events",
    "work_units",
    "jobs",
    "unit_transitions",
    "job_transitions",
)


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    qualified = [f"jobs.{name}" for name in TABLES]
    op.execute(f"LOCK TABLE {', '.join(qualified)} IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.jobs) THEN
        RAISE EXCEPTION 'jobs exist; downgrade would lose authoritative state'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute(f"DROP TABLE {', '.join(qualified)}")
    op.execute(
        "DROP FUNCTION jobs.guard_job(), jobs.guard_unit(), jobs.guard_event(), "
        "jobs.append_only(), jobs.guard_outbox()"
    )
