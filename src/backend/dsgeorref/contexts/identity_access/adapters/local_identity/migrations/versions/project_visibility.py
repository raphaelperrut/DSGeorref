"""Which projects everyone who signs in may read (EPIC-033, Owner 2026-12-26).

A project without a row is private, so the ones that already exist stay as they were.
"""

from alembic import op

revision = "identity_project_visibility_v6"
down_revision = "identity_profiles_v5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE identity.project_visibility (
      project_id uuid PRIMARY KEY,
      public boolean NOT NULL,
      revision bigint NOT NULL CHECK (revision > 0)
    )""")
    op.execute("REVOKE ALL ON identity.project_visibility FROM PUBLIC")


def downgrade() -> None:
    op.execute("LOCK TABLE identity.project_visibility IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM identity.project_visibility) THEN
        RAISE EXCEPTION 'chosen visibilities require preservation' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE identity.project_visibility")
