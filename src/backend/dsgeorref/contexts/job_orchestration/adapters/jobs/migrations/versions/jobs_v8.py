"""BC-010 jobs schema v8: GPU device and CPU fallback on attempts (EPIC-019 Lote 3).

The downgrade restores the v6 attempt guard and drops the columns.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v8"
down_revision = "jobs_v7"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v8.sql")
GUARD_V6 = Path(__file__).with_name("jobs_v6.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    v6 = GUARD_V6.read_text(encoding="utf-8")
    start = v6.index("CREATE OR REPLACE FUNCTION jobs.guard_attempt()")
    op.execute(v6[start : v6.index("$$;", start) + 3])
    op.execute(
        "ALTER TABLE jobs.attempts DROP CONSTRAINT attempts_placement, "
        "DROP COLUMN gpu_device, DROP COLUMN fallback"
    )
