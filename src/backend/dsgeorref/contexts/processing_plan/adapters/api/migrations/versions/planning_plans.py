"""BC-004 planning schema v1: immutable ProcessingPlans and persistent idempotency."""

from alembic import op

revision = "planning_plans_v1"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE FUNCTION planning.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN RAISE EXCEPTION 'append-only record' USING ERRCODE = '23514'; END $$""")
    op.execute("""CREATE TABLE planning.processing_plans (
      id uuid PRIMARY KEY, project_id uuid NOT NULL,
      digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
      document jsonb NOT NULL CHECK (document->>'id' = id::text
        AND document->>'project_id' = project_id::text AND document->>'digest' = digest),
      created_by uuid NOT NULL, created_at timestamptz NOT NULL
    )""")
    op.execute("CREATE INDEX processing_plans_project ON planning.processing_plans (project_id)")
    op.execute("""CREATE TABLE planning.requests (
      operation text NOT NULL, principal_id uuid NOT NULL,
      key_hash text NOT NULL CHECK (key_hash ~ '^[0-9a-f]{64}$'),
      payload_hash text NOT NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
      outcome_id uuid NOT NULL, created_at timestamptz NOT NULL,
      PRIMARY KEY (operation, principal_id, key_hash)
    )""")
    for table in ("processing_plans", "requests"):
        op.execute(f"""CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE
          ON planning.{table} FOR EACH ROW EXECUTE FUNCTION planning.append_only()""")
        op.execute(f"REVOKE ALL ON planning.{table} FROM PUBLIC")


def downgrade() -> None:
    op.execute("LOCK TABLE planning.processing_plans IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM planning.processing_plans) THEN
        RAISE EXCEPTION 'populated planning requires coordinated restore' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP TABLE planning.requests")
    op.execute("DROP TABLE planning.processing_plans")
    op.execute("DROP FUNCTION planning.append_only()")
