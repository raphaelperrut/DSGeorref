"""BC-003 workspace schema v2: persistent idempotency for mutating HTTP operations."""

from alembic import op

revision = "workspace_requests_v2"
down_revision = "workspace_catalog_v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE workspace.requests (
      operation text NOT NULL, principal_id uuid NOT NULL,
      key_hash text NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
      payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
      outcome_id uuid NOT NULL, created_at timestamptz NOT NULL,
      PRIMARY KEY (operation, principal_id, key_hash)
    )""")
    op.execute("""CREATE TRIGGER requests_append_only BEFORE UPDATE OR DELETE ON workspace.requests
      FOR EACH ROW EXECUTE FUNCTION workspace.append_only()""")
    op.execute("REVOKE ALL ON workspace.requests FROM PUBLIC")


def downgrade() -> None:
    op.execute("LOCK TABLE workspace.requests IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM workspace.requests) THEN
        RAISE EXCEPTION 'populated workspace requires coordinated restore' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE workspace.requests")
