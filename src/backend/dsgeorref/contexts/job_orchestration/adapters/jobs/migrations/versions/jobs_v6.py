"""BC-010 jobs schema v6: Resource Governor reservations on attempts and the wait reason.

EPIC-019 Lote 1. The downgrade restores the v3 attempt guard and drops the columns.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v6"
down_revision = "jobs_v5"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v6.sql")
GUARD_V3 = Path(__file__).with_name("jobs_v3.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    v3 = GUARD_V3.read_text(encoding="utf-8")
    start = v3.index("CREATE OR REPLACE FUNCTION jobs.guard_attempt()")
    op.execute(v3[start : v3.index("$$;", start) + 3])
    op.execute("DROP INDEX jobs.attempts_running")
    op.execute("ALTER TABLE jobs.work_units DROP COLUMN wait_reason")
    op.execute(
        "ALTER TABLE jobs.attempts DROP COLUMN reserved_memory_bytes, "
        "DROP COLUMN reserved_cpu_millicores, DROP COLUMN reserved_temp_disk_bytes, "
        "DROP COLUMN reserved_vram_bytes"
    )
