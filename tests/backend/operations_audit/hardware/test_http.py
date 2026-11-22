"""STORY-0513 (#152): GET /admin/resources and the install-time preflight command."""

import importlib.util
import json
import sys
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    create_development_app,
)
from dsgeorref.contexts.operations_audit.adapters.hardware import cli
from dsgeorref.contexts.operations_audit.adapters.hardware.migration import migrate

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
if "administration_asgi" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "administration_asgi",
        ROOT / "tests/backend/identity_access/administration/test_administration.py",
    )
    _module = importlib.util.module_from_spec(_spec)
    sys.modules["administration_asgi"] = _module
    _spec.loader.exec_module(_module)
AsgiClient = sys.modules["administration_asgi"].AsgiClient
PATH = "/api/v1/admin/resources"
OPENAPI = ROOT / "contracts/http/openapi.yaml"


@pytest.fixture
def surface(development_env, operations):
    return development_env, AsgiClient(create_development_app())


def as_(world, who):
    return {"Cookie": f"dsgeorref_session={world.sessions[who].secret}"}


def rows(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        return connection.execute(query, values).fetchall()


def test_administrator_reads_the_contract_shape(surface):
    world, http = surface
    response = http.get(PATH, headers=as_(world, "admin"))
    assert response.status_code == 200, response.body
    data = response.json()["data"]
    schema = OPENAPI.read_text(encoding="utf-8")
    assert "ResourceSnapshot:" in schema
    # ResourceSnapshot is closed: exactly these properties, the first four required.
    assert set(data) == {"capturedAt", "cpu", "memory", "disk", "gpu"}
    assert data["cpu"]["logicalCores"] >= 1 and data["memory"]["totalBytes"] > 0
    assert set(data["disk"]) == {"workspace_objects"}
    assert response.headers["cache-control"] == "no-store"
    # A second read within the window reuses the recorded snapshot.
    again = http.get(PATH, headers=as_(world, "admin")).json()["data"]
    assert again["capturedAt"] == data["capturedAt"]
    assert rows(world.dsn, "SELECT count(*) FROM operations.hardware_snapshots") == [(1,)]


@pytest.mark.parametrize(("who", "status"), (("editor", 403), ("leitor", 403), ("estranho", 403)))
def test_only_administrators_read_resources(surface, who, status):
    world, http = surface
    assert http.get(PATH, headers=as_(world, who)).status_code == status
    assert rows(world.dsn, "SELECT count(*) FROM operations.hardware_snapshots") == [(0,)]


@pytest.mark.parametrize(
    "headers",
    (
        {},
        {"Cookie": "dsgeorref_session=forged"},
        {"Authorization": "Bearer pat_forged"},
        {"Cookie": "dsgeorref_session=a; dsgeorref_session=b"},
    ),
)
def test_anonymous_and_forged_callers_are_refused(surface, headers):
    world, http = surface
    assert http.get(PATH, headers=headers).status_code == 401
    assert rows(world.dsn, "SELECT count(*) FROM operations.hardware_snapshots") == [(0,)]


def test_reads_and_denials_are_audited(surface):
    world, http = surface
    http.get(PATH, headers=as_(world, "admin"))
    http.get(PATH, headers=as_(world, "estranho"))
    audited = rows(
        world.dsn,
        "SELECT outcome, reason_code FROM identity.observations "
        "WHERE action = 'admin_resource:read' ORDER BY observed_at",
    )
    assert audited == [("COMMITTED", None), ("DENIED", "forbidden")]


def test_storage_failure_returns_no_partial_data(surface):
    world, http = surface
    dsn = world.dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    migrate(dsn, "downgrade")
    try:
        response = http.get(PATH, headers=as_(world, "admin"))
        assert response.status_code == 500 and response.json()["code"] == "internal_error"
        assert world.dsn not in response.body.decode()
    finally:
        migrate(dsn, "upgrade")


def test_preflight_command(operations, tmp_path, capsys):
    env = {"DSGEOREF_IDENTITY_DSN": operations, "DSGEOREF_WORKSPACE_OBJECTS_DIR": str(tmp_path)}
    code = cli.main(env)
    report = json.loads(capsys.readouterr().out)
    assert code == (0 if report["ready"] else cli.NOT_READY)
    assert {p["profileId"] for p in report["profiles"]} == {
        "cpu-classic",
        "gpu-accelerated",
        "hybrid",
    }
    # Without the workspace directory the CPU baseline cannot be confirmed: not ready.
    assert cli.main({"DSGEOREF_IDENTITY_DSN": operations}) == cli.NOT_READY
    assert json.loads(capsys.readouterr().out)["profiles"][0]["reasonCode"] == "disk_unavailable"


def test_preflight_command_fails_closed(capsys):
    secret = "preflight-secret-password"
    assert cli.main({"DSGEOREF_IDENTITY_DSN": f"postgresql://u:{secret}@127.0.0.1:1/absent"}) == 1
    assert cli.main({}) == 1
    captured = capsys.readouterr()
    assert secret not in captured.err + captured.out and captured.out == ""
