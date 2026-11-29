"""BC-010 jobs schema v10: the priority of a job (EPIC-068 Lote 2).

The downgrade drops the column and its constraint.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v10"
down_revision = "jobs_v9"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v10.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("ALTER TABLE jobs.jobs DROP CONSTRAINT jobs_priority, DROP COLUMN priority")
