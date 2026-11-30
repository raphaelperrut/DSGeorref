"""BC-010 jobs schema v12: the project_quota wait reason (EPIC-069 Lote 1).

The downgrade turns a stage waiting for project_quota back into project_share, the reason
v11 used for it, and restores the v11 constraint.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v12"
down_revision = "jobs_v11"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v12.sql")
V11_REASONS = (
    "'capacity_unknown','capacity_stale','circuit_open','project_share','job_share',"
    "'memory','cpu','temp_disk','vram','interactive_reserve','aging'"
)


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute(
        "UPDATE jobs.work_units SET wait_reason = 'project_share', revision = revision + 1"
        " WHERE wait_reason = 'project_quota'"
    )
    op.execute(
        "ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_wait_reason_check, "
        "ADD CONSTRAINT work_units_wait_reason_check CHECK (wait_reason IS NULL OR "
        f"wait_reason IN ({V11_REASONS}))"
    )
