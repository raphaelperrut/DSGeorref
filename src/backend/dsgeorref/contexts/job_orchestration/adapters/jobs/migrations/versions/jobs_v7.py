"""BC-010 jobs schema v7: waiting_since and the fairness wait reasons (EPIC-019 Lote 2).

The downgrade forgets the reasons v6 does not know and drops the column and indexes.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v7"
down_revision = "jobs_v6"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v7.sql")
# v6 knows only these reasons; the others are forgotten on the way down.
FORGET = """UPDATE jobs.work_units SET wait_reason = NULL WHERE wait_reason NOT IN
 ('capacity_unknown','capacity_stale','memory','cpu','temp_disk','vram')"""
RESTORE = """ALTER TABLE jobs.work_units ADD CONSTRAINT work_units_wait_reason_check
 CHECK (wait_reason IS NULL OR wait_reason IN
   ('capacity_unknown','capacity_stale','memory','cpu','temp_disk','vram'))"""


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP INDEX jobs.attempts_expired")
    op.execute("DROP INDEX jobs.work_units_waiting")
    op.execute("ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_waiting_since")
    op.execute("ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_wait_reason_check")
    op.execute(FORGET)
    op.execute("ALTER TABLE jobs.work_units DROP COLUMN waiting_since")
    op.execute(RESTORE)
