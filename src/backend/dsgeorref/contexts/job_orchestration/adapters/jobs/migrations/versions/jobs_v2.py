"""BC-010 jobs schema v2: leases with fencing, attempts and retry backoff (EPIC-014 Lote 2)."""

from pathlib import Path

from alembic import op

revision = "jobs_v2"
down_revision = "jobs_v1"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v2.sql")
GUARD_V1 = Path(__file__).with_name("jobs_v1.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.attempts) THEN
        RAISE EXCEPTION 'attempts exist; downgrade would lose lease history'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE jobs.attempts")
    op.execute("ALTER TABLE jobs.outbox DROP COLUMN available_at")
    op.execute("DROP FUNCTION jobs.guard_attempt()")
    op.execute(
        "ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_lease_only_while_running, "
        "DROP COLUMN lease_owner, DROP COLUMN lease_token, DROP COLUMN lease_expires_at, "
        "DROP COLUMN not_before"
    )
    # Restore the v1 guard (identity, revision and transitions only).
    v1 = GUARD_V1.read_text(encoding="utf-8")
    for function, trigger in (
        ("CREATE FUNCTION jobs.guard_unit()", "CREATE TRIGGER guard_unit"),
        ("CREATE FUNCTION jobs.guard_outbox()", "CREATE TRIGGER guard_outbox"),
    ):
        body = v1[v1.index(function) : v1.index(trigger)]
        op.execute(body.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
