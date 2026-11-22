"""Disposable PostgreSQL from the BC-002 fixtures, with the BC-014 operations schema."""

import importlib.util
import sys
from pathlib import Path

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
database = sys.modules["local_identity_fixtures"].database
NAME = "workspace_service_fixtures"
if NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        NAME, ROOT / "tests/backend/project_workspace/services/conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[NAME] = module
    spec.loader.exec_module(module)
world, development_env = sys.modules[NAME].world, sys.modules[NAME].development_env


@pytest.fixture
def operations(database):
    import psycopg
    from dsgeorref.contexts.operations_audit.adapters.hardware.migration import migrate

    migrate(database.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    with psycopg.connect(database) as connection:
        # Append-only: tests start from an empty table by dropping and recreating it.
        connection.execute("ALTER TABLE operations.hardware_snapshots DISABLE TRIGGER USER")
        connection.execute("DELETE FROM operations.hardware_snapshots")
        connection.execute("ALTER TABLE operations.hardware_snapshots ENABLE TRIGGER USER")
    return database
