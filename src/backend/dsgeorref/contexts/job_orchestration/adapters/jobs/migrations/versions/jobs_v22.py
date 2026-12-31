"""BC-010 jobs schema v22: what each delivered photo was made from (EPIC-049, ADR-090).

The downgrade only drops an index of what is still in `jobs.lot_photos`: nothing is lost.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v22"
down_revision = "jobs_v21"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v22.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP TABLE jobs.lot_origins")
