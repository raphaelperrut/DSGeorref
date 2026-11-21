"""Persist EPIC-011 drain operations and their outbox (policy 1.2.0, STORY-0052)."""

from alembic import op

revision = "identity_admin_drain_v4"
down_revision = "identity_login_throttle_v3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE identity.drains (
      id uuid PRIMARY KEY, requested_by uuid NOT NULL REFERENCES identity.accounts(id),
      state text NOT NULL CHECK (state IN ('accepted','draining','drained','failed')),
      revision bigint NOT NULL CHECK (revision >= 1),
      deadline timestamptz NOT NULL, created_at timestamptz NOT NULL,
      updated_at timestamptz NOT NULL, policy_version text NOT NULL,
      correlation_id uuid NOT NULL, CHECK (updated_at >= created_at)
    )""")
    # Distinct keys still contend for the single authoritative drain.
    op.execute("""CREATE UNIQUE INDEX one_active_drain ON identity.drains ((true))
      WHERE state IN ('accepted','draining')""")
    op.execute("""CREATE FUNCTION identity.protect_drain() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
     IF TG_OP='DELETE' THEN
      RAISE EXCEPTION 'drain history is append-only' USING ERRCODE='23514';
     END IF;
     IF (to_jsonb(NEW)-'state'-'revision'-'updated_at')<>
        (to_jsonb(OLD)-'state'-'revision'-'updated_at')
        OR NEW.revision<>OLD.revision+1
        OR NOT ((OLD.state='accepted' AND NEW.state IN ('draining','failed'))
             OR (OLD.state='draining' AND NEW.state IN ('drained','failed'))) THEN
      RAISE EXCEPTION 'drain transition not allowed' USING ERRCODE='23514';
     END IF;
     RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER protect_drain BEFORE UPDATE OR DELETE ON identity.drains
      FOR EACH ROW EXECUTE FUNCTION identity.protect_drain()""")
    op.execute("""CREATE TABLE identity.outbox (
      id uuid PRIMARY KEY, kind text NOT NULL CHECK (length(kind) > 0),
      aggregate_id uuid NOT NULL REFERENCES identity.drains(id), payload jsonb NOT NULL,
      created_at timestamptz NOT NULL, published_at timestamptz
    )""")
    op.execute(
        "CREATE INDEX outbox_pending ON identity.outbox (created_at) WHERE published_at IS NULL"
    )
    op.execute("CREATE INDEX observations_by_time ON identity.observations (observed_at, id)")
    op.execute("REVOKE ALL ON identity.drains, identity.outbox FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION identity.protect_drain() FROM PUBLIC")


def downgrade() -> None:
    op.execute("LOCK TABLE identity.drains, identity.outbox IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT FROM identity.drains) OR EXISTS (SELECT FROM identity.outbox) THEN
        RAISE EXCEPTION 'populated drain state requires preservation' USING ERRCODE='23514';
      END IF;
    END $$""")
    op.execute("DROP INDEX identity.observations_by_time")
    op.execute("DROP TABLE identity.outbox, identity.drains")
    op.execute("DROP FUNCTION identity.protect_drain()")
