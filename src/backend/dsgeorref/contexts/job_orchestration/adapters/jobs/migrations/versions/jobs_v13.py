"""BC-010 jobs schema v13: checkpoint compatibility manifests (EPIC-066 Lote 1).

The downgrade refuses while any checkpoint has a manifest: dropping it would leave a
compatibility digest nobody can explain. Otherwise it drops the columns and restores the
v3 guard.
"""

from pathlib import Path

from alembic import op

revision = "jobs_v13"
down_revision = "jobs_v12"
branch_labels = None
depends_on = None

DDL = Path(__file__).with_name("jobs_v13.sql")
GUARD_V3 = """CREATE OR REPLACE FUNCTION jobs.guard_checkpoint() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM jobs.attempts a WHERE a.id = NEW.attempt_id
    AND a.work_unit_id = NEW.work_unit_id AND a.state = 'running'
    AND a.spec_digest = NEW.spec_digest) THEN
  RAISE EXCEPTION 'a checkpoint belongs to the running attempt of the same spec'
    USING ERRCODE = '23514';
 END IF;
 RETURN NEW;
END $$"""


def upgrade() -> None:
    op.execute(DDL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM jobs.checkpoints WHERE manifest IS NOT NULL) THEN
        RAISE EXCEPTION 'checkpoints with a manifest exist; downgrade would lose them'
          USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute(GUARD_V3)
    op.execute(
        "ALTER TABLE jobs.checkpoints DROP CONSTRAINT checkpoints_manifest_digest, "
        "DROP CONSTRAINT checkpoints_manifest_text, DROP CONSTRAINT checkpoints_content_digest, "
        "DROP CONSTRAINT checkpoints_manifest_pair, DROP COLUMN content_digest, "
        "DROP COLUMN manifest"
    )
