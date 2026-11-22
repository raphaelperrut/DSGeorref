"""BC-003 workspace schema v1: projects, roots, content-addressed objects, assets,
artifact sets, lineage and outbox. Invariants are relational and enforced here."""

from pathlib import Path

from alembic import op

revision = "workspace_catalog_v1"
down_revision = None
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("workspace_catalog.sql")
TABLES = (
    "outbox, lineage_edges, artifact_items, artifact_sets, assets, objects, "
    "workspace_roots, projects"
)


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    qualified = ", ".join(f"workspace.{name.strip()}" for name in TABLES.split(","))
    op.execute(f"LOCK TABLE {qualified} IN ACCESS EXCLUSIVE MODE")
    # names come from the migration's own TABLES constant
    checks = " OR ".join(f"EXISTS (SELECT FROM {name})" for name in qualified.split(", "))  # nosec B608
    op.execute(f"""DO $$ BEGIN
      IF {checks} THEN
        RAISE EXCEPTION 'populated workspace requires coordinated restore' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute(f"DROP TABLE {qualified}")
    op.execute(
        "DROP FUNCTION workspace.guard_revision(), workspace.guard_asset(), "
        "workspace.guard_artifact_set(), workspace.guard_artifact_item(), "
        "workspace.guard_lineage(), workspace.append_only()"
    )
