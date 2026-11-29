"""BC-010 jobs schema v11: project quotas, their audit and the effective priority (EPIC-068 Lote 3).

The downgrade drops both tables and the column.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v11"
down_revision = "jobs_v10"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v11.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("ALTER TABLE jobs.attempts DROP CONSTRAINT attempts_priority, DROP COLUMN priority")
    op.execute("DROP TABLE jobs.project_quota_changes, jobs.project_quotas")
