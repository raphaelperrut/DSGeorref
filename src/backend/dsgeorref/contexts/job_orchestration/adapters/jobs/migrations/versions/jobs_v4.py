"""BC-010 jobs schema v4: batch items, chained stages and the blocked unit state.

EPIC-018 Lote 1. A downgrade is refused once a job has an item with more than one
stage or a blocked unit: v3 cannot represent it.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v4"
down_revision = "jobs_v3"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v4.sql")


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.work_units WHERE state = 'blocked' OR stage > 0)
         OR EXISTS (SELECT FROM jobs.items i WHERE i.key <> 'unit-' || i.position) THEN
        RAISE EXCEPTION 'batch items exist; downgrade would lose them' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TRIGGER guard_unit_item ON jobs.work_units")
    op.execute("DROP FUNCTION jobs.guard_unit_item()")
    op.execute("DROP INDEX jobs.work_units_by_item")
    op.execute(
        "ALTER TABLE jobs.work_units DROP CONSTRAINT work_units_state_check, "
        "ADD CONSTRAINT work_units_state_check CHECK (state IN "
        "('pending','running','succeeded','failed','cancelled','quarantined')), "
        "DROP COLUMN item_id, DROP COLUMN stage"
    )
    op.execute("DROP TABLE jobs.items")
    op.execute("DROP FUNCTION jobs.guard_item()")
    # unit_transitions is append-only by trigger; the downgrade lifts it for its own rows.
    op.execute("ALTER TABLE jobs.unit_transitions DISABLE TRIGGER unit_transitions_append_only")
    op.execute("DELETE FROM jobs.unit_transitions WHERE from_state = 'blocked'")
    op.execute("ALTER TABLE jobs.unit_transitions ENABLE TRIGGER unit_transitions_append_only")
    op.execute("DROP TABLE jobs.item_transitions")
