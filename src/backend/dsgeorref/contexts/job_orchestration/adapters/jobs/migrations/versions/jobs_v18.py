"""BC-010 jobs schema v18: where a person says the photos of a lot are (EPIC-033, ADR-082).

The region is a hint: the search begins around its sheets and goes on to the whole country when
the lot is not there. `proceed` is the person's own order to go on without enough disk.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v18"
down_revision = "jobs_v17"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v18.sql")


def _guard(columns: str) -> str:
    """The function of v17 with the columns that never change."""
    text = Path(__file__).with_name("jobs_v17.sql").read_text(encoding="utf-8")
    made = text[text.index("CREATE FUNCTION jobs.guard_lot()") :]
    made = made[: made.index("END $$;") + len("END $$;")].replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"
    )
    for row in ("NEW", "OLD"):
        kept = "".join(f", {row}.{name}" for name in columns.split())
        made = made.replace(f"{row}.created_at)", f"{row}.created_at{kept})")
    return made


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))
    op.execute(_guard("region region_sheets proceed"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.lots WHERE region IS NOT NULL OR proceed) THEN
        RAISE EXCEPTION 'lots with a region exist; downgrade would lose it' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute(_guard(""))
    op.execute(
        "ALTER TABLE jobs.lots DROP COLUMN region, DROP COLUMN region_sheets, DROP COLUMN proceed"
    )
