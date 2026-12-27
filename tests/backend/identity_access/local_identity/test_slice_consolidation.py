"""An OIDC session issues and revokes a PAT against one PostgreSQL state."""

import psycopg
import pytest
from conftest import Runtime
from dsgeorref.contexts.identity_access.adapters.local_identity.oidc import ValidatingOidcProvider
from dsgeorref.contexts.identity_access.application.local_identity.federation import Federation
from dsgeorref.contexts.identity_access.domain.local_identity.credentials import digest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from oidc_fixture import SignedProvider, config


def test_oidc_session_can_issue_and_revoke_pat(runtime: Runtime, record_property):
    assert_oidc_session_can_issue_and_revoke_pat(runtime, record_property)


def assert_oidc_session_can_issue_and_revoke_pat(runtime: Runtime, record_property):
    r = runtime
    transport = SignedProvider("pending")
    federation = Federation(r.tx, ValidatingOidcProvider(config(), transport))
    assert federation.tx is r.accounts.tx is r.tokens.tx
    state, transport.nonce = federation.begin("browser", r.browser(), r.issued.secret)
    federated, linked = federation.callback(state, "browser", "signed-code")
    assert linked
    token = r.tokens.issue(
        federated.secret, "session", ["authorization:check"], "consolidation", r.browser(federated)
    )
    assert r.access.authenticate(pat=token.secret).account.id == r.account.id
    with r.uow() as store:
        assert store.get("bootstrap", {"singleton": True})["administrator_id"] == r.account.id
        assert store.get("tokens", {"id": token.token.id})["secret_hash"] == digest(token.secret)
        assert store.get("sessions", {"id": federated.session.id})["oidc_link_id"]
        pending = store.get("oidc_transactions", {"state_hash": digest(state)})
        assert (
            pending["account_id"] == r.account.id and pending["session_id"] == r.issued.session.id
        )
        assert pending["state"] == "consumed"
    # Slice-1 token authority accepts the slice-2 OIDC session; unlink revokes only linked sessions.
    r.tokens.revoke(federated.secret, "session", token.token.id, r.browser(federated))
    federation.unlink(r.issued.secret, federated.session.oidc_link_id, r.browser())
    for credential in ({"session": federated.secret}, {"pat": token.secret}):
        with pytest.raises(Denied) as denied:
            r.access.authenticate(**credential)
        assert denied.value.code == "unauthorized"
    assert r.access.authenticate(session=r.issued.secret).account.id == r.account.id
    with r.uow() as store:
        assert store.get("tokens", {"id": token.token.id})["state"] == "revoked"
        assert store.get("sessions", {"id": federated.session.id})["state"] == "revoked"
        assert len(store.rows("accounts", {"administrator": True})) == 1
        for action, target in (
            ("revoke", token.token.id),
            ("unlink", federated.session.oidc_link_id),
        ):
            assert (
                len(
                    store.rows(
                        "observations",
                        {"action": action, "target_id": target, "outcome": "COMMITTED"},
                    )
                )
                == 1
            )
    with psycopg.connect(r.dsn) as connection:
        assert connection.execute(
            "SELECT version_num FROM identity.alembic_version"
        ).fetchone() == ("identity_project_visibility_v6",)
        assert connection.execute("""SELECT convalidated FROM pg_constraint
            WHERE conname='oidc_transaction_session_owner_fk'""").fetchone() == (True,)
    record_property(
        "runtime_observed",
        "same account/bootstrap; explicit OIDC link -> session -> "
        "PAT -> durable token revoke + unlink; both denied; local session valid; "
        "one audit per mutation; existing validated v2 schema",
    )
