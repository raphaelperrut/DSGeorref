"""STORY-0052/0053/0054: drain, idempotency, audit query and their failure paths.

Runs against the disposable PostgreSQL of the identity suite. Eligibility is a fake
upstream port: REQ-AUTH-IMPL-007 quantitative evidence remains deferred to BP-003.
"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from dsgeorref.contexts.identity_access.adapters.local_identity.postgres import PostgresStore
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.identity_access.domain.local_identity.web import Provenance

KEY = "drain-key-0000000001"


class AsgiResponse:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status_code, self.headers, self.body = status, headers, body

    def json(self):
        return json.loads(self.body)


class AsgiClient:
    """Minimal in-process ASGI caller; avoids adding an HTTP client dependency to CI."""

    def __init__(self, app) -> None:
        self.app = app

    def request(self, method, url, headers=None, json_body=None):
        path, _, query = url.partition("?")
        body = json.dumps(json_body).encode() if json_body is not None else b""
        raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        if json_body is not None:
            raw.append((b"content-type", b"application/json"))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "headers": raw,
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
        }
        sent: list[dict] = []
        received = iter([{"type": "http.request", "body": body, "more_body": False}])

        async def receive():
            return next(received, {"type": "http.disconnect"})

        async def send(message):
            sent.append(message)

        asyncio.run(self.app(scope, receive, send))
        start = next(m for m in sent if m["type"] == "http.response.start")
        headers_out = {k.decode(): v.decode() for k, v in start["headers"]}
        content = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return AsgiResponse(start["status"], headers_out, content)

    def post(self, url, json=None, headers=None):
        return self.request("POST", url, headers, json)

    def get(self, url, headers=None):
        return self.request("GET", url, headers)


def drain(a, key=KEY, deadline=600, reason=None, issued=None, request="browser"):
    issued = issued or a.admin_session
    provenance = a.browser(issued) if request == "browser" else request
    return a.controls.drain(issued.secret, "session", provenance, key, deadline, reason)


def denied(code, call, *args, **kwargs):
    with pytest.raises(Denied) as error:
        call(*args, **kwargs)
    assert error.value.code == code


def pat(a, scopes, issued=None):
    from dsgeorref.contexts.identity_access.application.local_identity.tokens import Tokens

    issued = issued or a.admin_session
    return Tokens(a.tx).issue(issued.secret, "session", scopes, uuid4().hex, a.browser(issued))


def test_req_auth_impl_001(admin):
    """Sessions stay server-side and revocable: a revoked session cannot drain."""
    a = admin
    assert drain(a)["state"] == "accepted"
    with a.tx.access.uow() as store:
        store.update(
            "sessions",
            {"id": a.admin_session.session.id},
            {"state": "revoked", "revision": a.admin_session.session.revision + 1},
        )
    denied("unauthorized", drain, a, key="drain-key-0000000002")
    denied("unauthorized", a.controls.audit, a.admin_session.secret, "session")
    assert a.count("observations", "action='post_admin_drain' AND outcome='DENIED'") == 1
    assert a.count("observations", "action='get_admin_audit' AND outcome='DENIED'") == 1


def test_req_auth_impl_002(admin):
    """Administration reuses the versioned Argon2id profile; it adds no password path."""
    a = admin
    profile = a.tx.access.profile
    with a.tx.access.uow() as store:
        row = store.get("accounts", {"id": a.admin.id})
    assert row is not None
    prefix = f"$argon2id$v=19$m={profile.memory_kib},t={profile.iterations},p={profile.lanes}$"
    assert row["password_hash"].startswith(prefix)
    assert a.tx.passwords is not None and a.tx.access.profile is profile


def test_req_auth_impl_003(admin):
    """A browser drain requires same-origin provenance and the session CSRF token."""
    a = admin
    session = a.admin_session
    for request in (
        None,
        Provenance(a.browser(session).origin, "same-origin", None),
        Provenance(a.browser(session).origin, "same-origin", "wrong-csrf"),
        Provenance("https://evil.example.test", "cross-site", session.csrf),
    ):
        denied("forbidden", drain, a, request=request)
    assert a.count("drains") == 0
    assert a.count("requests", "operation='post_admin_drain'") == 0
    assert drain(a)["state"] == "accepted"


def test_req_auth_impl_004(admin):
    """PATs are scoped and revocable; the scope is required, no CSRF for bearer use."""
    a = admin
    drainer = pat(a, ["admin_drain:create"])
    reader = pat(a, ["audit:list"])
    result = a.controls.drain(drainer.secret, "pat", None, KEY, 300, None)
    assert result["state"] == "accepted"
    denied("forbidden", a.controls.drain, reader.secret, "pat", None, KEY + "x", 300, None)
    denied("forbidden", a.controls.audit, drainer.secret, "pat")
    assert a.controls.audit(reader.secret, "pat")["items"]
    with a.tx.access.uow() as store:
        store.update(
            "tokens",
            {"id": reader.token.id},
            {"state": "revoked", "revision": reader.token.revision + 1},
        )
    denied("unauthorized", a.controls.audit, reader.secret, "pat")
    # A non-administrator cannot mint an administrative PAT.
    denied("forbidden", pat, a, ["admin_drain:create"], a.user_session)


def test_req_auth_impl_006(admin):
    """Authorization is central and server-side: no administrator flag, no grant."""
    a = admin
    denied("forbidden", drain, a, issued=a.user_session)
    denied("forbidden", a.controls.audit, a.user_session.secret, "session")
    # A project owner role never grants an instance permission.
    project = uuid4()
    with a.tx.access.uow() as store:
        store.insert(
            "memberships",
            {"project_id": project, "account_id": a.user.id, "role": "owner", "revision": 1},
        )
    denied("forbidden", drain, a, issued=a.user_session)
    assert a.count("drains") == 0


def test_epic_011_backend(admin):
    """Drain lifecycle, idempotent replay, single active drain, outbox and audit query."""
    a = admin
    first = drain(a, reason="maintenance")
    assert drain(a, reason="maintenance") == first
    denied("conflict", drain, a, reason="other")
    denied("conflict", drain, a, key="drain-key-0000000099")
    assert a.count("drains") == 1
    assert a.count("requests", "operation='post_admin_drain'") == 1
    assert a.count("observations", "action='post_admin_drain' AND outcome='COMMITTED'") == 1

    operation = UUID(first["operationId"])
    assert a.controls.transition(operation, "draining")["state"] == "draining"
    assert a.controls.transition(operation, "draining")["state"] == "draining"  # redelivery
    denied("precondition_failed", a.controls.transition, operation, "accepted")
    assert a.controls.transition(operation, "drained")["state"] == "drained"
    denied("precondition_failed", a.controls.transition, operation, "failed")
    denied("validation_failed", a.controls.transition, operation, "unknown")
    denied("not_found", a.controls.transition, uuid4(), "draining")
    assert a.count("outbox", "aggregate_id=%s", (operation,)) == 3
    assert a.count("observations", "target_id=%s", (operation,)) == 3
    # Replay after completion returns the stored operation; a terminal drain admits a new one.
    assert drain(a, reason="maintenance")["state"] == "drained"
    assert drain(a, key="drain-key-0000000100")["state"] == "accepted"

    page = a.controls.audit(a.admin_session.secret, "session", limit=2)
    assert len(page["items"]) == 2 and page["page"]["nextCursor"]
    seen = {item["auditId"] for item in page["items"]}
    cursor = page["page"]["nextCursor"]
    while cursor:
        page = a.controls.audit(a.admin_session.secret, "session", cursor=cursor, limit=2)
        assert seen.isdisjoint(item["auditId"] for item in page["items"])
        seen |= {item["auditId"] for item in page["items"]}
        cursor = page["page"]["nextCursor"]
    only = a.controls.audit(
        a.admin_session.secret, "session", actor=a.admin.id, action="post_admin_drain"
    )
    assert {item["action"] for item in only["items"]} == {"post_admin_drain"}
    for item in only["items"]:
        assert set(item) == {"auditId", "actorId", "action", "resource", "occurredAt", "outcome"}
        assert item["outcome"] in {"committed", "denied"}
    future = a.controls.audit(a.admin_session.secret, "session", after=datetime.now(UTC))
    assert future == {"items": [], "page": {"nextCursor": None, "limit": 100}}


def test_invalid_input_is_rejected_before_any_write(admin):
    a = admin
    for deadline in (29, 86401, "600", 600.0, None, True):
        denied("validation_failed", drain, a, deadline=deadline)
    denied("validation_failed", drain, a, reason="x" * 501)
    denied("validation_failed", drain, a, key="short")
    denied("validation_failed", drain, a, key=" " * 20)
    for kwargs in (
        {"limit": 0},
        {"limit": 201},
        {"cursor": "not-a-cursor!"},
        {"after": datetime(2026, 1, 1)},
        {"action": ""},
    ):
        denied("validation_failed", a.controls.audit, a.admin_session.secret, "session", **kwargs)
    assert a.count("drains") == 0 and a.count("requests", "operation='post_admin_drain'") == 0


def test_throttle_not_open_denies_without_effect(admin):
    a = admin
    a.gate["open"] = False
    denied("rate_limited", drain, a)
    denied("rate_limited", a.controls.audit, a.admin_session.secret, "session")
    assert a.count("drains") == 0 and a.count("requests", "operation='post_admin_drain'") == 0
    assert a.count("observations", "reason_code='rate_limited'") == 2


def test_audit_failure_rolls_back_key_drain_and_outbox(admin, monkeypatch):
    a = admin
    original = PostgresStore.audit

    def failing(self, actor, action, *args, **kwargs):
        if action == "post_admin_drain" and args[1] == "COMMITTED":
            raise Denied("internal_error")
        return original(self, actor, action, *args, **kwargs)

    monkeypatch.setattr(PostgresStore, "audit", failing)
    denied("internal_error", drain, a)
    assert (
        a.count("drains") == 0
        and a.count("requests", "operation='post_admin_drain'") == 0
        and a.count("outbox") == 0
    )
    monkeypatch.setattr(PostgresStore, "audit", original)
    assert drain(a)["state"] == "accepted"


def test_concurrent_requests_serialize_on_postgres(admin):
    a = admin
    with ThreadPoolExecutor(8) as pool:
        same = list(pool.map(lambda _: drain(a), range(8)))
    assert len({result["operationId"] for result in same}) == 1
    assert a.count("drains") == 1

    a.controls.transition(UUID(same[0]["operationId"]), "failed")

    def attempt(index):
        try:
            return drain(a, key=f"drain-key-concurrent-{index:04d}")
        except Denied as error:
            return error.code

    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(attempt, range(8)))
    accepted = [outcome for outcome in outcomes if isinstance(outcome, dict)]
    assert len(accepted) == 1
    assert [outcome for outcome in outcomes if not isinstance(outcome, dict)] == ["conflict"] * 7
    assert a.count("drains", "state IN ('accepted','draining')") == 1


def test_database_guards_transitions_and_history(admin):
    a = admin
    operation = drain(a)["operationId"]
    with psycopg.connect(a.dsn) as connection:
        for statement in (
            "UPDATE identity.drains SET state='drained', revision=revision+1 WHERE id=%s",
            "UPDATE identity.drains SET state='draining', revision=revision+2 WHERE id=%s",
            "UPDATE identity.drains SET deadline=now(), revision=revision+1 WHERE id=%s",
            "DELETE FROM identity.drains WHERE id=%s",
        ):
            with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
                connection.execute(statement, (operation,))
        with pytest.raises(psycopg.errors.UniqueViolation), connection.transaction():
            connection.execute(
                """INSERT INTO identity.drains SELECT gen_random_uuid(), requested_by,
                   'accepted', 1, deadline, created_at, updated_at, policy_version,
                   correlation_id FROM identity.drains WHERE id=%s""",
                (operation,),
            )


def test_http_admin_drain_and_audit(admin):
    from importlib import import_module

    from conftest import ADMIN, ORIGIN
    from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
    from dsgeorref.contexts.identity_access.domain.local_identity.web import WebPolicy
    from fastapi import FastAPI

    a = admin
    app = FastAPI()
    import_module(ADMIN + ".http").register(app, a.controls, WebResponses(WebPolicy(ORIGIN)))
    client = AsgiClient(app)
    token = pat(a, ["admin_drain:create", "audit:list"]).secret
    bearer = {"Authorization": f"Bearer {token}", "Idempotency-Key": KEY}
    body = {"deadlineSeconds": 120}

    response = client.post("/api/v1/admin/drain", json=body, headers=bearer)
    assert response.status_code == 202
    assert response.json()["data"]["state"] == "accepted"
    assert client.post("/api/v1/admin/drain", json=body, headers=bearer).json() == response.json()
    conflict = client.post("/api/v1/admin/drain", json={"deadlineSeconds": 121}, headers=bearer)
    assert (conflict.status_code, conflict.json()["code"]) == (409, "conflict")
    assert conflict.headers["content-type"] == "application/problem+json"

    missing = client.post("/api/v1/admin/drain", json=body, headers={"Idempotency-Key": KEY})
    assert missing.status_code == 401
    no_key = client.post(
        "/api/v1/admin/drain", json=body, headers={"Authorization": bearer["Authorization"]}
    )
    assert (no_key.status_code, no_key.json()["code"]) == (422, "validation_failed")
    cookie = {"Cookie": f"dsgeorref_session={a.user_session.secret}", "Idempotency-Key": KEY}
    cookie |= {
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "X-CSRF-Token": a.user_session.csrf,
    }
    assert client.post("/api/v1/admin/drain", json=body, headers=cookie).status_code == 403

    page = client.get(
        "/api/v1/admin/audit?limit=1", headers={"Authorization": bearer["Authorization"]}
    )
    assert page.status_code == 200
    assert page.json()["page"]["limit"] == 1 and len(page.json()["items"]) == 1
    bad = client.get(
        "/api/v1/admin/audit?cursor=%25%25", headers={"Authorization": bearer["Authorization"]}
    )
    assert (bad.status_code, bad.json()["code"]) == (422, "validation_failed")
