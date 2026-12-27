"""What the screens show of each account: name and INPE e-mail (EPIC-031, Owner 2026-12-26)."""

from alembic import op

revision = "identity_profiles_v5"
down_revision = "identity_admin_drain_v4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE identity.profiles (
      account_id uuid PRIMARY KEY REFERENCES identity.accounts(id),
      display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 80),
      inpe_email text CHECK (length(inpe_email) BETWEEN 3 AND 254),
      temporary_password boolean NOT NULL,
      revision bigint NOT NULL CHECK (revision > 0)
    )""")
    op.execute("REVOKE ALL ON identity.profiles FROM PUBLIC")


def downgrade() -> None:
    op.execute("LOCK TABLE identity.profiles IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM identity.profiles) THEN
        RAISE EXCEPTION 'populated profiles require preservation' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE identity.profiles")
