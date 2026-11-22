"""BC-014 operations schema v1: append-only hardware preflight snapshots."""

from pathlib import Path

from alembic import op

revision = "operations_hardware_v1"
down_revision = None
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("operations_hardware.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    # Snapshots are re-derivable evidence; dropping them loses only history.
    op.execute("DROP TABLE operations.hardware_snapshots")
    op.execute("DROP FUNCTION operations.append_only()")
