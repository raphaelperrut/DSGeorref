"""STORY-0055 acceptance: EPIC-011 through the real development composition root.

Unlike test_administration.py, requests go through create_development_app: the same
policy files, the real LoginThrottle as eligibility and the FastAPI routes.
"""

import json
from dataclasses import asdict
from uuid import UUID

import pytest
from conftest import ADMIN, ORIGIN, USERS_POLICY
from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    create_development_app,
)
from test_administration import AsgiClient

LIMIT = 6


@pytest.fixture
def http(admin, monkeypatch, tmp_path):
    profile = asdict(admin.tx.access.profile)
    profile.update(version="development-tests", approved=False)
    profile.pop("development")
    for field in ("session_absolute", "session_idle", "pat_lifetime", "oidc_lifetime"):
        profile[field] = profile[field].total_seconds()
    (tmp_path / "security.json").write_text(json.dumps(profile), encoding="utf-8")
    throttle = {
        "version": "development-tests",
        "limit_after": LIMIT,
        "lock_after": LIMIT + 1,
        "window_seconds": 120,
        "cooldown_seconds": 60,
        "lock_seconds": 120,
    }
    (tmp_path / "throttle.json").write_text(json.dumps(throttle), encoding="utf-8")
    for name, value in {
        "DSN": admin.dsn,
        "ORIGIN": "https://localhost",
        "MODE": "development",
        "SECURITY_PROFILE": str(tmp_path / "security.json"),
        "THROTTLE_PROFILE": str(tmp_path / "throttle.json"),
        "THROTTLE_KEY_HEX": "aa" * 32,
        "REPLAY_KEY_HEX": "bb" * 32,
        "POLICY": str(USERS_POLICY),
    }.items():
        monkeypatch.setenv(f"DSGEOREF_IDENTITY_{name}", value)
    assert ADMIN and ORIGIN
    return AsgiClient(create_development_app())


def browser(issued, key=None):
    headers = {
        "Cookie": f"dsgeorref_session={issued.secret}",
        "Origin": "https://localhost",
        "Sec-Fetch-Site": "same-origin",
        "X-CSRF-Token": issued.csrf,
    }
    return headers | ({"Idempotency-Key": key} if key else {})


def problem(response, status, code):
    assert response.status_code == status, response.body
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == code


def test_epic_011_aceite_happy_path(admin, http):
    a = admin
    first = http.post(
        "/api/v1/admin/drain",
        json={"deadlineSeconds": 600, "reason": "janela de manutenção"},
        headers=browser(a.admin_session, "aceite-drain-key-0001"),
    )
    assert first.status_code == 202
    drain = first.json()["data"]
    assert drain["state"] == "accepted"
    replay = http.post(
        "/api/v1/admin/drain",
        json={"deadlineSeconds": 600, "reason": "janela de manutenção"},
        headers=browser(a.admin_session, "aceite-drain-key-0001"),
    )
    assert (replay.status_code, replay.json()) == (202, first.json())

    # The administrator mints a scoped PAT and reads the audit trail with it.
    issued = http.post(
        "/api/v1/auth/tokens",
        json={"name": "auditoria", "scopes": ["audit:list"]},
        headers=browser(a.admin_session, "aceite-token-key-0001"),
    )
    assert issued.status_code == 201, issued.body
    bearer = {"Authorization": f"Bearer {issued.json()['data']['token']}"}
    # Throttle admissions are recorded anonymously under the same action; filter by actor.
    page = http.get(
        f"/api/v1/admin/audit?action=post_admin_drain&actorId={a.admin.id}", headers=bearer
    )
    assert page.status_code == 200
    events = page.json()["items"]
    assert [event["resource"] for event in events] == [drain["operationId"]]
    assert events[0]["actorId"] == str(a.admin.id) and events[0]["outcome"] == "committed"

    # The runtime reports progress; the trail and the replay reflect the stored state.
    a.controls.transition(UUID(drain["operationId"]), "draining")
    a.controls.transition(UUID(drain["operationId"]), "drained")
    trail = http.get(f"/api/v1/admin/audit?actorId={a.admin.id}&limit=200", headers=bearer)
    assert "post_admin_drain" in {event["action"] for event in trail.json()["items"]}
    after = http.get("/api/v1/admin/audit?action=drain_drained", headers=bearer).json()
    assert [event["resource"] for event in after["items"]] == [drain["operationId"]]
    assert a.count("drains", "state='drained'") == 1
    assert a.count("outbox") == 3


def test_epic_011_aceite_negative_paths(admin, http):
    a = admin
    body = {"deadlineSeconds": 300}
    key = "aceite-negativo-0001"
    # Authentication and browser provenance.
    problem(
        http.post("/api/v1/admin/drain", json=body, headers={"Idempotency-Key": key}),
        401,
        "unauthorized",
    )
    no_csrf = browser(a.admin_session, key)
    no_csrf.pop("X-CSRF-Token")
    problem(http.post("/api/v1/admin/drain", json=body, headers=no_csrf), 403, "forbidden")
    cross = browser(a.admin_session, key) | {"Origin": "https://evil.example.test"}
    problem(http.post("/api/v1/admin/drain", json=body, headers=cross), 403, "forbidden")
    # Authorization: a non-administrator and an unscoped PAT are denied.
    problem(
        http.post("/api/v1/admin/drain", json=body, headers=browser(a.user_session, key)),
        403,
        "forbidden",
    )
    problem(http.get("/api/v1/admin/audit", headers=browser(a.user_session)), 403, "forbidden")
    escalation = http.post(
        "/api/v1/auth/tokens",
        json={"name": "x", "scopes": ["admin_drain:create"]},
        headers=browser(a.user_session, "aceite-token-key-0002"),
    )
    assert escalation.status_code == 403
    # Validation of the published request shape.
    for invalid in ({"deadlineSeconds": 29}, {"deadlineSeconds": "600"}, {"extra": 1}, {}):
        problem(
            http.post("/api/v1/admin/drain", json=invalid, headers=browser(a.admin_session, key)),
            422,
            "validation_failed",
        )
    problem(
        http.post("/api/v1/admin/drain", json=body, headers=browser(a.admin_session, "short")),
        422,
        "validation_failed",
    )
    problem(
        http.get("/api/v1/admin/audit?limit=0", headers=browser(a.admin_session)),
        422,
        "validation_failed",
    )
    problem(
        http.get("/api/v1/admin/audit?cursor=%25", headers=browser(a.admin_session)),
        422,
        "validation_failed",
    )
    assert a.count("drains") == 0
    # Idempotency conflict and the single active drain.
    assert (
        http.post(
            "/api/v1/admin/drain", json=body, headers=browser(a.admin_session, key)
        ).status_code
        == 202
    )
    problem(
        http.post(
            "/api/v1/admin/drain",
            json={"deadlineSeconds": 301},
            headers=browser(a.admin_session, key),
        ),
        409,
        "conflict",
    )
    problem(
        http.post(
            "/api/v1/admin/drain",
            json=body,
            headers=browser(a.admin_session, "aceite-negativo-0002"),
        ),
        409,
        "conflict",
    )
    # The real throttle closes the operation once its budget is spent; nothing is written.
    statuses = [
        http.post(
            "/api/v1/admin/drain",
            json=body,
            headers=browser(a.admin_session, f"aceite-limite-{i:04d}"),
        ).status_code
        for i in range(LIMIT + 2)
    ]
    assert statuses[-1] == 429 and set(statuses) <= {409, 429}
    assert a.count("drains") == 1
    assert a.count("observations", "action='post_admin_drain' AND reason_code='rate_limited'") >= 1
    # A revoked session loses access immediately.
    with a.tx.access.uow() as store:
        store.update(
            "sessions",
            {"id": a.admin_session.session.id},
            {"state": "revoked", "revision": a.admin_session.session.revision + 1},
        )
    problem(http.get("/api/v1/admin/audit", headers=browser(a.admin_session)), 401, "unauthorized")
