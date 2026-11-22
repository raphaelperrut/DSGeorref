"""Disposable PostgreSQL fixtures for STORY-0052 drain, idempotency and audit."""

import importlib.util
import sys
from dataclasses import asdict, dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

import psycopg
import pytest

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
LEGACY = ROOT / "tests/backend/identity_access/local_identity"
if "local_identity_fixtures" not in sys.modules:
    spec = importlib.util.spec_from_file_location("local_identity_fixtures", LEGACY / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
base = sys.modules["local_identity_fixtures"]
ORIGIN, PASSWORD, synthetic_profile, database = (
    base.ORIGIN,
    base.PASSWORD,
    base.synthetic_profile,
    base.database,
)
INSTANCE = (
    "dsgeorref.contexts.identity_access.adapters.usuarios-e-papeis-da-instancia."
    "acc-auth-impl-parte-1.runtime"
)
ADMIN = (
    "dsgeorref.contexts.identity_access.adapters."
    "limites-idempotencia-audit-log-e-controles-administrat"
)
USERS_POLICY = (
    ROOT / "contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json"
)
TABLES = """identity.accounts,identity.bootstrap,identity.memberships,identity.oidc_links,
  identity.sessions,identity.tokens,identity.requests,identity.oidc_transactions,
  identity.ceremonies,identity.observations,identity.throttle_buckets,
  identity.throttle_decisions,identity.drains,identity.outbox"""


@dataclass
class Admin:
    tx: Any
    controls: Any
    admin: Any
    admin_session: Any
    user: Any
    user_session: Any
    dsn: str
    gate: dict[str, bool]

    def browser(self, issued: Any) -> Any:
        from dsgeorref.contexts.identity_access.domain.local_identity.web import Provenance

        return Provenance(ORIGIN, "same-origin", issued.csrf)

    def count(self, table: str, where: str = "true", values: tuple = ()) -> int:
        with psycopg.connect(self.dsn) as connection:
            row = connection.execute(
                f"SELECT count(*) FROM identity.{table} WHERE {where}", values
            ).fetchone()
            assert row is not None
            return int(row[0])


@pytest.fixture
def admin(database):
    from dsgeorref.contexts.identity_access.application.local_identity.accounts import (
        LocalAccounts,
    )
    from dsgeorref.contexts.identity_access.domain.local_identity.credentials import (
        digest,
        opaque,
        uuid7,
    )
    from dsgeorref.contexts.identity_access.domain.local_identity.models import Account
    from dsgeorref.contexts.identity_access.domain.local_identity.web import (
        Provenance,
        WebPolicy,
    )

    with psycopg.connect(database) as connection:
        connection.execute(f"TRUNCATE {TABLES} CASCADE")
        connection.execute("INSERT INTO identity.bootstrap VALUES (true,'available',NULL,1)")
    # Fake upstream eligibility port: open unless a test closes it (REQ-AUTH-IMPL-007 deferred).
    gate = {"open": True}
    tx = import_module(INSTANCE).build_transactions(
        database,
        synthetic_profile(),
        WebPolicy(ORIGIN),
        lambda store, operation, actor: gate["open"],
        opaque().encode(),
        USERS_POLICY,
        installation_authorized=True,
    )
    tx, controls = import_module(ADMIN + ".runtime").build_administration(tx)
    account, issued, _recovery = LocalAccounts(tx).bootstrap(
        "admin", PASSWORD, "bootstrap-admin-key", Provenance(ORIGIN, "same-origin")
    )
    user = Account(uuid7(), "operator", tx.passwords.hash(PASSWORD), digest(opaque()))
    with tx.access.uow() as store:
        store.insert("accounts", asdict(user))
        user_session = tx.session(store, user.id)
    return Admin(tx, controls, account, issued, user, user_session, database, gate)
