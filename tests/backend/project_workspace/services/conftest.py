"""BC-002 + BC-003 composition on disposable PostgreSQL and a temporary workspace root."""

import importlib.util
import json
import shlex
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
PASSWORD, synthetic_profile, database = base.PASSWORD, base.synthetic_profile, base.database
ORIGIN = "https://localhost"
# Same command-line contract as a real scanner; flags content carrying the test marker.
CLEAN_SCANNER = shlex.join([sys.executable, "-I", str(Path(__file__).with_name("fake_scanner.py"))])
USERS = ROOT / "contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json"
IDENTITY = """identity.accounts,identity.bootstrap,identity.memberships,identity.oidc_links,
  identity.sessions,identity.tokens,identity.requests,identity.oidc_transactions,
  identity.ceremonies,identity.observations,identity.throttle_buckets,
  identity.throttle_decisions,identity.drains,identity.outbox"""
WORKSPACE = """workspace.requests,workspace.outbox,workspace.lineage_edges,
  workspace.artifact_items,workspace.artifact_sets,workspace.assets,workspace.objects,
  workspace.workspace_roots,workspace.projects"""


@dataclass
class World:
    dsn: str
    runtime: Any
    sessions: dict[str, Any]
    accounts: dict[str, Any]
    root_id: Any
    root_path: Path
    objects_dir: Path

    def credential(self, who: str, *, browser: bool = True):
        from dsgeorref.contexts.identity_access.domain.local_identity.web import Provenance
        from dsgeorref.contexts.project_workspace.application.catalog.ports import Credential

        issued = self.sessions[who]
        request = Provenance(ORIGIN, "same-origin", issued.csrf) if browser else None
        return Credential(issued.secret, "session", request)

    def member(self, project, who: str, role: str) -> None:
        with self.runtime.tx.access.uow() as store:
            store.insert(
                "memberships",
                {
                    "project_id": project,
                    "account_id": self.accounts[who].id,
                    "role": role,
                    "revision": 1,
                },
            )

    def sql(self, query: str, values: tuple = ()) -> list:
        with psycopg.connect(self.dsn) as connection:
            cursor = connection.execute(query, values)
            return cursor.fetchall() if cursor.description else []


@pytest.fixture
def world(database, tmp_path):
    from dsgeorref.contexts.identity_access.application.local_identity.accounts import (
        LocalAccounts,
    )
    from dsgeorref.contexts.identity_access.domain.local_identity.credentials import (
        digest,
        opaque,
    )
    from dsgeorref.contexts.identity_access.domain.local_identity.models import Account
    from dsgeorref.contexts.identity_access.domain.local_identity.web import (
        Provenance,
        WebPolicy,
    )
    from dsgeorref.contexts.project_workspace.adapters.catalog.migration import migrate
    from dsgeorref.contexts.project_workspace.adapters.catalog.postgres import uuid7
    from dsgeorref.contexts.project_workspace.adapters.catalog.runtime import build_workspace

    migrate(database.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(database) as connection:
        connection.execute(f"TRUNCATE {IDENTITY} CASCADE")
        connection.execute(f"TRUNCATE {WORKSPACE} CASCADE")
        connection.execute("INSERT INTO identity.bootstrap VALUES (true,'available',NULL,1)")
    root_path, objects_dir = tmp_path / "acervo", tmp_path / "objetos"
    (root_path / "lote").mkdir(parents=True)
    (root_path / "lote" / "cena.tif").write_bytes(b"GeoTIFF sintetico " * 1000)
    root_id = uuid7()
    with psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO workspace.workspace_roots VALUES "
            "(%s,'acervo',%s,true,'{browse}',1,now(),now())",
            (root_id, str(root_path)),
        )
    tx = import_module(
        "dsgeorref.contexts.identity_access.adapters.usuarios-e-papeis-da-instancia."
        "acc-auth-impl-parte-1.runtime"
    ).build_transactions(
        database,
        synthetic_profile(),
        WebPolicy(ORIGIN),
        lambda store, operation, actor: True,
        opaque().encode(),
        USERS,
        installation_authorized=True,
    )
    tx, _controls = import_module(
        "dsgeorref.contexts.identity_access.adapters."
        "limites-idempotencia-audit-log-e-controles-administrat.runtime"
    ).build_administration(tx)
    runtime = build_workspace(tx, database, str(objects_dir), scanner_command=CLEAN_SCANNER)
    admin, admin_session, _ = LocalAccounts(runtime.tx).bootstrap(
        "admin", PASSWORD, "bootstrap-workspace-key", Provenance(ORIGIN, "same-origin")
    )
    accounts, sessions = {"admin": admin}, {"admin": admin_session}
    for name in ("editor", "leitor", "estranho"):
        account = Account(uuid7(), name, runtime.tx.passwords.hash(PASSWORD), digest(opaque()))
        with runtime.tx.access.uow() as store:
            store.insert("accounts", asdict(account))
            sessions[name] = runtime.tx.session(store, account.id)
        accounts[name] = account
    return World(database, runtime, sessions, accounts, root_id, root_path, objects_dir)


@pytest.fixture
def development_env(world, monkeypatch, tmp_path):
    """Environment for create_development_app with the workspace enabled."""
    profile = asdict(world.runtime.tx.access.profile)
    profile.update(version="development-tests", approved=False)
    profile.pop("development")
    for field in ("session_absolute", "session_idle", "pat_lifetime", "oidc_lifetime"):
        profile[field] = profile[field].total_seconds()
    (tmp_path / "security.json").write_text(json.dumps(profile), encoding="utf-8")
    throttle = {
        "version": "development-tests",
        "limit_after": 50,
        "lock_after": 51,
        "window_seconds": 120,
        "cooldown_seconds": 60,
        "lock_seconds": 120,
    }
    (tmp_path / "throttle.json").write_text(json.dumps(throttle), encoding="utf-8")
    for name, value in {
        "DSN": world.dsn,
        "ORIGIN": ORIGIN,
        "MODE": "development",
        "SECURITY_PROFILE": str(tmp_path / "security.json"),
        "THROTTLE_PROFILE": str(tmp_path / "throttle.json"),
        "THROTTLE_KEY_HEX": "aa" * 32,
        "REPLAY_KEY_HEX": "bb" * 32,
        "POLICY": str(USERS),
    }.items():
        monkeypatch.setenv(f"DSGEOREF_IDENTITY_{name}", value)
    monkeypatch.setenv("DSGEOREF_WORKSPACE_OBJECTS_DIR", str(world.objects_dir))
    monkeypatch.setenv("DSGEOREF_WORKSPACE_SCANNER", CLEAN_SCANNER)
    return world
