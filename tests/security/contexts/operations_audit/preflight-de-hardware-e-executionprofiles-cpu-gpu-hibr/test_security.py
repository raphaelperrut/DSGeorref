"""STORY-0514 (#153): threats, authorization and failures of the hardware preflight.

The GPU tool is attacked through the real wiring: a hostile `nvidia-smi` placed first
on PATH answers GET /admin/resources, as it would on a compromised or broken host.
"""

import importlib.util
import os
import sys
import time
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    create_development_app,
)
from dsgeorref.contexts.identity_access.application.local_identity.tokens import Tokens
from dsgeorref.contexts.identity_access.domain.local_identity.web import Provenance
from dsgeorref.contexts.operations_audit.adapters.hardware.probe import GPU_QUERY, MAX_OUTPUT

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
ORIGIN = "https://localhost"


def install_tool(tmp_path, monkeypatch, body):
    """Put an executable `nvidia-smi` first on PATH; it logs each argv it receives."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    tool = folder / "nvidia-smi"
    log = tmp_path / "calls.log"
    tool.write_text(
        f"#!{sys.executable} -I\n"
        "import sys\n"
        f"open({str(log)!r}, 'a').write(repr(sys.argv[1:]) + '\\n')\n" + body,
        encoding="utf-8",
    )
    tool.chmod(0o700)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ.get('PATH', '')}")
    return log


def read(world, who="admin"):
    http = AsgiClient(create_development_app())
    return http.get(PATH, headers={"Cookie": f"dsgeorref_session={world.sessions[who].secret}"})


def snapshots(dsn):
    with psycopg.connect(dsn) as connection:
        return connection.execute("SELECT count(*) FROM operations.hardware_snapshots").fetchone()[
            0
        ]


@pytest.mark.parametrize(
    "body",
    (
        "print('<script>alert(1)</script>, 1, 2, 3')\n",
        "sys.stdout.write('0, GPU, 100, 50, 550\\x00\\n')\n",
        "sys.exit(9)\n",
        "import os\nos.write(1, b'\\xff' * 4096)\n",
    ),
)
def test_hostile_gpu_tool_yields_probe_failed(
    development_env, operations, tmp_path, monkeypatch, body
):
    install_tool(tmp_path, monkeypatch, body)
    response = read(development_env)
    assert response.status_code == 200, response.body
    assert response.json()["data"]["gpu"] == {"state": "probe_failed", "devices": []}


def test_endless_output_is_cut_and_the_tool_killed(
    development_env, operations, tmp_path, monkeypatch
):
    install_tool(
        tmp_path, monkeypatch, "while True:\n    sys.stdout.write('0, GPU, 1, 1, 1\\n' * 4096)\n"
    )
    started = time.monotonic()
    response = read(development_env)
    assert time.monotonic() - started < 8
    assert response.json()["data"]["gpu"]["state"] == "probe_failed"
    assert MAX_OUTPUT <= 64 * 1024


def test_tool_output_is_data_never_executed(development_env, operations, tmp_path, monkeypatch):
    # Relative target inside the test directory: any shell evaluation would create it.
    monkeypatch.chdir(tmp_path)
    marker = tmp_path / "pwned"
    name = "$(touch pwned)`touch pwned`;touch pwned"
    log = install_tool(tmp_path, monkeypatch, f"print('0, {name}, 8192, 4096, 550.54')\n")
    response = read(development_env)
    devices = response.json()["data"]["gpu"]["devices"]
    assert devices[0]["name"] == name and not marker.exists()
    # The tool receives only the fixed query; no caller input reaches its argv.
    assert log.read_text(encoding="utf-8").splitlines() == [repr(list(GPU_QUERY))]


def test_read_flood_runs_the_probe_once(development_env, operations, tmp_path, monkeypatch):
    log = install_tool(tmp_path, monkeypatch, "print('0, GPU, 8192, 4096, 550.54')\n")
    for _ in range(30):
        assert read(development_env).status_code == 200
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    assert snapshots(development_env.dsn) == 1


def test_non_administrators_never_trigger_the_probe(
    development_env, operations, tmp_path, monkeypatch
):
    log = install_tool(tmp_path, monkeypatch, "print('0, GPU, 8192, 4096, 550.54')\n")
    for who in ("editor", "leitor", "estranho"):
        assert read(development_env, who).status_code == 403
    assert not log.exists() and snapshots(development_env.dsn) == 0


def test_tokens_need_the_explicit_scope(development_env, operations):
    world = development_env
    tokens = Tokens(world.runtime.tx)
    admin = world.sessions["admin"]
    browser = Provenance(ORIGIN, "same-origin", admin.csrf)
    http = AsgiClient(create_development_app())
    narrow = tokens.issue(admin.secret, "session", ["project:list"], "hw-pat-narrow-0001", browser)
    scoped = tokens.issue(
        admin.secret, "session", ["admin_resource:read"], "hw-pat-scoped-0001", browser
    )
    bearer = lambda token: {"Authorization": f"Bearer {token.secret}"}  # noqa: E731
    assert http.get(PATH, headers=bearer(narrow)).status_code == 403
    assert http.get(PATH, headers=bearer(scoped)).status_code == 200


def test_evidence_is_not_readable_or_writable_by_public(operations):
    with psycopg.connect(operations) as connection:
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            granted = connection.execute(
                "SELECT has_table_privilege('public', 'operations.hardware_snapshots', %s)",
                (privilege,),
            ).fetchone()[0]
            assert granted is False, privilege
