"""BC-010 jobs schema v9: pause per item (EPIC-067 Lote 3).

The downgrade drops the column and its constraint.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v9"
down_revision = "jobs_v8"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v9.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute(
        "ALTER TABLE jobs.items DROP CONSTRAINT items_pause_only_when_open, DROP COLUMN paused_at"
    )
