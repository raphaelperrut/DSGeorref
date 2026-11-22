"""STORY-0065: backup and restore validation through the development HTTP surface."""

import importlib.util
import sys
from pathlib import Path

from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    create_development_app,
)

ROOT = next(
    path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").is_file()
)
if "administration_asgi" not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        "administration_asgi",
        ROOT / "tests/backend/identity_access/administration/test_administration.py",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["administration_asgi"] = module
    spec.loader.exec_module(module)
AsgiClient = sys.modules["administration_asgi"].AsgiClient


def test_epic_013_integracao(backup_env):
    w = backup_env
    http = AsgiClient(create_development_app())

    def headers(who, key):
        issued = w.sessions[who]
        return {
            "Cookie": f"dsgeorref_session={issued.secret}",
            "Origin": "https://localhost",
            "Sec-Fetch-Site": "same-origin",
            "X-CSRF-Token": issued.csrf,
            "Idempotency-Key": key,
        }

    # Some content in the workspace so the backup carries objects.
    project = http.post(
        "/api/v1/projects", json={"name": "Backup"}, headers=headers("admin", "projeto-backup-0001")
    ).json()["data"]
    entry = http.get(
        f"/api/v1/workspace/entries?rootId={w.root_id}", headers=headers("admin", "x" * 16)
    ).json()["items"][0]
    files = http.get(
        f"/api/v1/workspace/entries?rootId={w.root_id}&parentId={entry['entryId']}",
        headers=headers("admin", "x" * 16),
    ).json()["items"]
    asset = http.post(
        f"/api/v1/projects/{project['projectId']}/assets",
        json={"workspaceEntryId": files[0]["entryId"]},
        headers=headers("admin", "asset-backup-00001"),
    )
    assert asset.status_code == 201, asset.body

    # Only administrators back up; the request is idempotent and settles in the response.
    denied = http.post(
        "/api/v1/admin/backups", json={}, headers=headers("editor", "backup-0000000001")
    )
    assert denied.status_code == 403
    created = http.post(
        "/api/v1/admin/backups",
        json={"label": "antes da produção"},
        headers=headers("admin", "backup-0000000001"),
    )
    assert created.status_code == 202, created.body
    data = created.json()["data"]
    assert data["state"] == "complete" and len(data["manifestSha256"]) == 64
    replay = http.post(
        "/api/v1/admin/backups",
        json={"label": "antes da produção"},
        headers=headers("admin", "backup-0000000001"),
    )
    assert replay.json()["data"]["backupSetId"] == data["backupSetId"]
    conflict = http.post(
        "/api/v1/admin/backups",
        json={"label": "outro"},
        headers=headers("admin", "backup-0000000001"),
    )
    assert (conflict.status_code, conflict.json()["code"]) == (409, "conflict")
    bad = http.post(
        "/api/v1/admin/backups",
        json={"classes": ["segredos"]},
        headers=headers("admin", "backup-0000000002"),
    )
    assert (bad.status_code, bad.json()["code"]) == (422, "validation_failed")

    # Restore validation performs a real restore into a scratch database.
    check = http.post(
        "/api/v1/admin/restores/validate",
        json={"backupSetId": data["backupSetId"]},
        headers=headers("admin", "restore-000000001"),
    )
    assert check.status_code == 202, check.body
    assert check.json()["data"]["state"] == "passed" and check.json()["data"]["findings"] == []
    assert (
        http.post(
            "/api/v1/admin/restores/validate",
            json={"backupSetId": data["backupSetId"]},
            headers=headers("leitor", "restore-000000002"),
        ).status_code
        == 403
    )
    missing = http.post(
        "/api/v1/admin/restores/validate",
        json={"backupSetId": "00000000-0000-7000-8000-000000000000"},
        headers=headers("admin", "restore-000000003"),
    )
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    no_csrf = headers("admin", "backup-0000000009")
    no_csrf.pop("X-CSRF-Token")
    assert http.post("/api/v1/admin/backups", json={}, headers=no_csrf).status_code == 403
    assert w.sql("SELECT count(*) FROM provenance.backup_sets") == [(1,)]
