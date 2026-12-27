"""STORY-0246/0247 (#146, #147): offensive tests over every route and hostile ingest.

Every route of the development app (the widest surface) is attacked without
credentials, with oversized or chunked bodies and with malformed JSON. A route added
later must be listed in ROUTES, so it cannot skip this suite.
"""

import asyncio
import json
import re
import stat
import sys
import uuid

import psycopg
import pytest
from conftest import fixtures
from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    create_development_app,
)
from dsgeorref.contexts.identity_access.adapters.local_identity.limits import MAX_BODY_BYTES
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.project_workspace.domain.catalog.model import encode_entry

CLEAN_SCANNER = fixtures.CLEAN_SCANNER

ORIGIN = "https://localhost"
MARKER = b"DSGEOREF-HOSTILE-TEST-MARKER"
ROUTES = {
    ("DELETE", "/api/v1/auth/session"),
    ("POST", "/api/v1/auth/session"),
    ("POST", "/api/v1/auth/bootstrap"),
    ("POST", "/api/v1/auth/tokens"),
    ("GET", "/api/v1/auth/oidc/callback"),
    ("GET", "/api/v1/authorization/check"),
    ("POST", "/api/v1/admin/drain"),
    ("GET", "/api/v1/admin/audit"),
    ("GET", "/api/v1/admin/resources"),
    ("POST", "/api/v1/admin/backups"),
    ("POST", "/api/v1/admin/restores/validate"),
    ("GET", "/api/v1/projects"),
    ("POST", "/api/v1/projects"),
    ("GET", "/api/v1/projects/{projectId}"),
    ("PATCH", "/api/v1/projects/{projectId}"),
    ("DELETE", "/api/v1/projects/{projectId}"),
    ("GET", "/api/v1/projects/{projectId}/members"),
    ("POST", "/api/v1/projects/{projectId}/members"),
    ("GET", "/api/v1/workspace/roots"),
    ("GET", "/api/v1/workspace/entries"),
    ("POST", "/api/v1/projects/{projectId}/assets"),
    ("GET", "/api/v1/assets/{assetId}"),
    # EPIC-017 REST of jobs (OpenAPI 2.7.0).
    ("POST", "/api/v1/projects/{projectId}/jobs"),
    ("GET", "/api/v1/jobs/{jobId}"),
    ("POST", "/api/v1/jobs/{jobId}/cancel"),
    ("POST", "/api/v1/jobs/{jobId}/resume"),
    ("GET", "/api/v1/jobs/{jobId}/events"),
    # EPIC-018 batch control (OpenAPI 2.8.0).
    ("POST", "/api/v1/jobs/{jobId}/pause"),
    ("POST", "/api/v1/jobs/{jobId}/priority"),
    ("GET", "/api/v1/jobs/{jobId}/items"),
    ("POST", "/api/v1/jobs/{jobId}/items/{itemId}/cancel"),
    # EPIC-067 pause and resume one image (OpenAPI 2.10.0).
    ("POST", "/api/v1/jobs/{jobId}/items/{itemId}/pause"),
    ("POST", "/api/v1/jobs/{jobId}/items/{itemId}/resume"),
    # EPIC-019 Resource Governor state (OpenAPI 2.9.0).
    ("GET", "/api/v1/admin/governor"),
    # EPIC-068 project quotas (OpenAPI 2.12.0).
    ("GET", "/api/v1/admin/projects/{projectId}/quota"),
    ("PUT", "/api/v1/admin/projects/{projectId}/quota"),
    # EPIC-069 timeline and scheduler metrics (OpenAPI 2.14.0).
    ("GET", "/api/v1/jobs/{jobId}/attempts"),
    ("GET", "/api/v1/admin/scheduler/metrics"),
    # EPIC-069 progress and ETA (OpenAPI 2.15.0).
    ("GET", "/api/v1/jobs/{jobId}/progress"),
    # EPIC-069 SLOs (OpenAPI 2.16.0).
    ("GET", "/api/v1/admin/scheduler/slos"),
    # EPIC-104 scheduler bundle (OpenAPI 2.20.0).
    ("GET", "/api/v1/admin/jobs/{jobId}/scheduler-bundle"),
    # EPIC-069 diagnosis (OpenAPI 2.17.0).
    ("GET", "/api/v1/jobs/{jobId}/diagnosis"),
    # EPIC-031 own account and accounts (OpenAPI 2.21.0).
    ("GET", "/api/v1/auth/session"),
    ("PUT", "/api/v1/auth/password"),
    ("PUT", "/api/v1/auth/account"),
    ("GET", "/api/v1/admin/accounts"),
    ("POST", "/api/v1/admin/accounts"),
    ("POST", "/api/v1/admin/accounts/{accountId}/password"),
    # EPIC-033 who sees and works in a project (OpenAPI 2.23.0).
    ("GET", "/api/v1/people"),
    ("GET", "/api/v1/projects/{projectId}/access"),
    ("PUT", "/api/v1/projects/{projectId}/access"),
    # EPIC-029 ProcessingPlans and capabilities (API-004).
    ("POST", "/api/v1/projects/{projectId}/processing-plans"),
    ("GET", "/api/v1/processing-plans/{planId}"),
    ("POST", "/api/v1/processing-plans/{planId}/preview"),
    ("GET", "/api/v1/capabilities"),
}
# Without OIDC configured the callback reports an unavailable provider.
UPSTREAM = {("GET", "/api/v1/auth/oidc/callback"): 502}


def server_fault(method, path, status):
    return status >= 500 and status != UPSTREAM.get((method, path))


def call(app, method, path, headers=(), chunks=(b"",)):
    """Raw ASGI call: `chunks` arrive as separate messages, like a chunked upload."""
    target, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": target,
        "raw_path": target.encode(),
        "query_string": query.encode(),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 443),
    }
    pending = [
        {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        for index, chunk in enumerate(chunks)
    ]
    sent = []

    async def receive():
        return pending.pop(0) if pending else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, body


@pytest.fixture
def surface(development_env, monkeypatch, tmp_path):
    from dsgeorref.contexts.artifact_provenance.adapters.backup.migration import migrate
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import (
        migrate as migrate_jobs,
    )
    from dsgeorref.contexts.operations_audit.adapters.hardware.migration import (
        migrate as migrate_operations,
    )

    migrate(development_env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")
    migrate_operations(
        development_env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade"
    )
    migrate_jobs(
        development_env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade"
    )
    from dsgeorref.contexts.processing_plan.adapters.api.migration import (
        migrate as migrate_planning,
    )

    migrate_planning(
        development_env.dsn.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade"
    )
    monkeypatch.setenv("DSGEOREF_BACKUP_DIR", str(tmp_path / "backups"))
    app = create_development_app()
    found = {
        (method, route.path)
        for route in app.routes
        for method in getattr(route, "methods", None) or ()
        if route.path.startswith("/api/")
    }
    assert found == ROUTES, found ^ ROUTES
    return development_env, app


def concrete(path):
    return re.sub(r"\{[^}]+\}", lambda _m: str(uuid.uuid4()), path)


def session(world, who):
    issued = world.sessions[who]
    return [
        ("Cookie", f"dsgeorref_session={issued.secret}"),
        ("Origin", ORIGIN),
        ("Sec-Fetch-Site", "same-origin"),
        ("X-CSRF-Token", issued.csrf),
        ("Idempotency-Key", f"offensive-{uuid.uuid4().hex}"),
        ("Content-Type", "application/json"),
    ]


def test_every_route_rejects_anonymous_callers(surface):
    _world, app = surface
    for method, path in sorted(ROUTES):
        for headers in ([], [("Origin", ORIGIN)], [("Authorization", "Bearer forged-token")]):
            status, _, _ = call(app, method, concrete(path), headers, (b"{}",))
            assert not 200 <= status < 300, (method, path, headers, status)
            assert not server_fault(method, path, status), (method, path, headers, status)


def test_every_route_bounds_request_bodies(surface):
    world, app = surface
    big = b"x" * (MAX_BODY_BYTES + 1)
    half = b" " * (MAX_BODY_BYTES // 2 + 1)
    for method, path in sorted(ROUTES):
        url, auth = concrete(path), session(world, "admin")
        attacks = (
            ([*auth, ("Content-Length", str(len(big)))], (big,)),
            (auth, (half, half)),  # chunked, no declared length
            ([*auth, ("Content-Length", "12"), ("Content-Length", "2")], (b"{}",)),
            ([*auth, ("Content-Length", "-1")], (b"{}",)),
        )
        for headers, chunks in attacks:
            status, out, body = call(app, method, url, headers, chunks)
            assert status == 422 and json.loads(body)["code"] == "validation_failed", (
                method,
                path,
                status,
            )
            assert out["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "payload",
    (b"{", b"[]", b'"x"', b"null", b"\xff\xfe", b"[" * 5000 + b"]" * 5000, b'{"name": {"$ne": 1}}'),
)
def test_malformed_bodies_never_cause_internal_errors(surface, payload):
    world, app = surface
    for method, path in sorted(ROUTES):
        for who in ("admin", "estranho"):
            status, _, _ = call(app, method, concrete(path), session(world, who), (payload,))
            assert not server_fault(method, path, status), (method, path, who, status)
            if who == "estranho" and method != "GET":
                assert not 200 <= status < 300, (method, path, status)


def _ingest(world, monkeypatch, name, content, **env):
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    (world.root_path / "lote" / name).write_bytes(content)
    project = world.runtime.projects.create(
        world.credential("admin"), f"hostil-{uuid.uuid4().hex[:12]}", f"Hostil {name}"
    )
    world.member(project["id"], "editor", "editor")
    app = create_development_app()
    body = json.dumps({"workspaceEntryId": encode_entry(world.root_id, f"lote/{name}")}).encode()
    return call(
        app, "POST", f"/api/v1/projects/{project['id']}/assets", session(world, "editor"), (body,)
    )


def _published(world):
    objects = [p for p in (world.objects_dir / "objects").glob("*/*/*") if p.is_file()]
    return objects, list((world.objects_dir / "tmp").iterdir())


def test_hostile_ingest_is_limited_scanned_and_fail_closed(surface, monkeypatch):
    world, _app = surface
    status, _, body = _ingest(world, monkeypatch, "eicar.tif", b"GeoTIFF " + MARKER)
    assert (status, json.loads(body)["code"]) == (422, "validation_failed")
    assert _published(world) == ([], [])
    limit = {"DSGEOREF_WORKSPACE_MAX_ASSET_BYTES": "1024"}
    status, _, body = _ingest(world, monkeypatch, "grande.tif", b"0" * 1025, **limit)
    assert (status, json.loads(body)["code"]) == (422, "validation_failed")
    assert _published(world) == ([], [])
    for scanner in (
        None,
        "/nonexistent/clamdscan",
        f"{sys.executable} -c 'raise SystemExit(2)'",
    ):
        status, _, body = _ingest(
            world, monkeypatch, "limpo.tif", b"GeoTIFF limpo", DSGEOREF_WORKSPACE_SCANNER=scanner
        )
        assert (status, json.loads(body)["code"]) == (500, "internal_error"), scanner
        assert _published(world) == ([], [])
    clean = {**limit, "DSGEOREF_WORKSPACE_SCANNER": CLEAN_SCANNER}
    status, _, body = _ingest(world, monkeypatch, "limpo.tif", b"GeoTIFF limpo", **clean)
    assert status == 201, body
    assert len(_published(world)[0]) == 1
    # Unrelated rows are not left behind by refused attempts.
    with psycopg.connect(world.dsn) as connection:
        assert connection.execute("SELECT count(*) FROM workspace.assets").fetchone() == (1,)


def test_backup_directory_is_private(surface, tmp_path, monkeypatch):
    world, _app = surface
    from dsgeorref.contexts.artifact_provenance.adapters.backup.runtime import build_provenance

    shared = tmp_path / "shared-backups"
    shared.mkdir(mode=0o755)
    runtime = build_provenance(world.runtime.tx, world.dsn, str(shared), str(world.objects_dir))
    assert stat.S_IMODE(shared.stat().st_mode) == 0o700
    assert runtime.engine.path(uuid.uuid4()).parent == shared
    link = tmp_path / "link-backups"
    link.symlink_to(shared, target_is_directory=True)
    with pytest.raises(Denied):
        build_provenance(world.runtime.tx, world.dsn, str(link), str(world.objects_dir))
