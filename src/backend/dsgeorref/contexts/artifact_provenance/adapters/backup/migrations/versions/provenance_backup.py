"""BC-013 provenance schema v1: backup sets, restore validations, retention, outbox."""

from pathlib import Path

from alembic import op

revision = "provenance_backup_v1"
down_revision = None
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("provenance_backup.sql")
TABLES = (
    "requests",
    "outbox",
    "retention_events",
    "retention_policies",
    "restore_validations",
    "backup_sets",
)


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    qualified = [f"provenance.{name}" for name in TABLES]
    op.execute(f"LOCK TABLE {', '.join(qualified)} IN ACCESS EXCLUSIVE MODE")
    populated = " OR ".join(f"EXISTS (SELECT FROM {name})" for name in qualified)  # nosec B608
    op.execute(f"""DO $$ BEGIN
      IF {populated} THEN
        RAISE EXCEPTION 'populated provenance requires coordinated restore' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute(f"DROP TABLE {', '.join(qualified)}")
    op.execute(
        "DROP FUNCTION provenance.guard_backup(), provenance.guard_validation(), "
        "provenance.append_only()"
    )
