"""Focused runtime checks for the provisional venue input on disposable PostgreSQL."""

import json
import ssl
from dataclasses import fields
from functools import partial
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import UUID

import conftest as identity_fixtures
import pytest
import test_development_surface
import test_http
from conftest import PASSWORD
from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
    _security_profile,
    create_development_app,
    create_production_app,
)
from dsgeorref.contexts.identity_access.adapters.local_identity.crypto import ArgonPasswords
from dsgeorref.contexts.identity_access.domain.local_identity.credentials import digest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.identity_access.domain.local_identity.policy import SecurityProfile
from test_development_surface import _tls_files

database = identity_fixtures.database
installation = identity_fixtures.installation
development = test_development_surface.development

PROFILE = Path(__file__).with_name("venue-qualification-security-profile-v1.0.0.json")
ORIGIN = "https://localhost"
ENV_PROFILE = "DSGEOREF_IDENTITY_SECURITY_PROFILE"
PHC = "$argon2id$v=19$m=65536,t=3,p=1$"


def test_exact_schema_argon2id_and_concurrency():
    raw = json.loads(PROFILE.read_bytes())
    assert set(raw) == {field.name for field in fields(SecurityProfile)} - {"development"}
    profile = _security_profile(PROFILE, development=True)
    passwords = ArgonPasswords(profile)
    assert profile.hash_concurrency == 1
    first, second = passwords.hash(PASSWORD), passwords.hash(PASSWORD)
    assert first != second and first.startswith(PHC) and second.startswith(PHC)
    assert passwords.verify(PASSWORD, first)
    assert not passwords.verify("wrong-synthetic-password", first)
    with pytest.raises(Denied, match=r"^internal_error$"):
        passwords.verify(PASSWORD, first.replace("m=65536", "m=131072"))
    with passwords._budget:
        with pytest.raises(Denied, match=r"^internal_error$"):
            passwords.hash(PASSWORD)
        with pytest.raises(Denied, match=r"^internal_error$"):
            passwords.verify(PASSWORD, first)
    assert passwords.verify(PASSWORD, first)


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"approved": True},
        {"version": "bc002-unapproved"},
        {"memory_kib": 7},
        {"hash_concurrency": 0},
        {"session_idle": 1801},
        {"io_timeout": "2"},
    ],
)
def test_runtime_rejects_invalid_profiles(development, monkeypatch, tmp_path, overrides):
    monkeypatch.setenv(ENV_PROFILE, str(PROFILE))
    with pytest.raises(RuntimeError, match=r"^Invalid or missing BC-002 runtime configuration$"):
        create_production_app()
    bad = tmp_path / "invalid.json"
    raw = json.loads(PROFILE.read_bytes())
    if overrides:
        raw.update(overrides)
    else:
        del raw["session_absolute"]
    bad.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(ENV_PROFILE, str(bad))
    with pytest.raises(
        RuntimeError, match=r"^Invalid or missing BC-002 development configuration$"
    ):
        create_development_app()


@pytest.fixture
def tls_client(monkeypatch, tmp_path):
    key, cert = _tls_files(tmp_path)
    monkeypatch.setattr(
        test_http, "Config", partial(test_http.Config, ssl_keyfile=str(key), ssl_certfile=str(cert))
    )
    opener = build_opener(
        ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=str(cert)))
    )

    def send(base, method, path, headers=None, body=None):
        target = base.replace("http://127.0.0.1", ORIGIN) + path
        arguments = dict(headers or {})
        if body is not None:
            arguments["Content-Type"] = "application/json"
        request = Request(
            target,
            method=method,
            headers=arguments,
            data=json.dumps(body).encode() if body is not None else None,
        )
        try:
            return opener.open(request, timeout=5)
        except HTTPError as failure:
            return failure

    return send


def test_exact_profile_tls_readiness(development, monkeypatch, tls_client):
    monkeypatch.setenv(ENV_PROFILE, str(PROFILE))
    monkeypatch.setenv("DSGEOREF_IDENTITY_ORIGIN", "http://localhost")
    with pytest.raises(
        RuntimeError, match=r"^Invalid or missing BC-002 development configuration$"
    ):
        create_development_app()
    monkeypatch.setenv("DSGEOREF_IDENTITY_ORIGIN", ORIGIN)
    with test_http.running_server(create_development_app()) as base:
        test_http.assert_problem(tls_client(base, "DELETE", test_http.PATH), 401, "unauthorized")


def test_exact_profile_session_and_web_controls(development, installation, monkeypatch, tls_client):
    monkeypatch.setenv(ENV_PROFILE, str(PROFILE))
    staged = {}
    app = create_development_app(installation_authorized=True, stage_recovery=staged.__setitem__)

    def headers(key, **extra):
        return {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "Idempotency-Key": key, **extra}

    with test_http.running_server(app) as base:
        body = {"username": "candidate-admin", "password": PASSWORD}
        with tls_client(
            base,
            "POST",
            "/api/v1/auth/bootstrap",
            headers("candidate-bootstrap-01"),
            {**body, "displayName": "Candidate"},
        ) as bootstrap:
            assert bootstrap.status == 202
        paired = []
        for username in (body["username"], "absent-account"):
            with tls_client(
                base,
                "POST",
                test_http.PATH,
                headers("candidate-invalid-login"),
                {"username": username, "password": "wrong-synthetic-password"},
            ) as failure:
                assert "Set-Cookie" not in failure.headers
                paired.append((failure.status, json.load(failure)))
        assert paired[0] == paired[1] and paired[0][0] == 401
        assert paired[0][1]["code"] == "invalid_credentials"

        with tls_client(
            base, "POST", test_http.PATH, headers("candidate-valid-login"), body
        ) as login:
            assert login.status == 202
            raw_cookie = login.headers["Set-Cookie"]
            assert all(flag in raw_cookie for flag in ("Secure", "HttpOnly", "SameSite=Strict"))
            cookie = SimpleCookie(raw_cookie)["dsgeorref_session"].value
            revision = login.headers["ETag"]
            data = json.load(login)["data"]
        session = {"id": UUID(data["sessionId"])}
        with installation.access.uow() as store:
            persisted = store.get("sessions", session)
            assert persisted["secret_hash"] == digest(cookie)
            assert persisted["csrf_hash"] == digest(data["csrfToken"])
            assert (persisted["expires_at"] - persisted["idle_expires_at"]).total_seconds() == 1500

        logout = headers(
            "candidate-valid-logout", Cookie=f"dsgeorref_session={cookie}", **{"If-Match": revision}
        )
        test_http.assert_problem(
            tls_client(base, "DELETE", test_http.PATH, logout), 401, "unauthorized"
        )
        logout["X-CSRF-Token"] = data["csrfToken"]
        cross_origin = {**logout, "Origin": "https://other.invalid"}
        test_http.assert_problem(
            tls_client(base, "DELETE", test_http.PATH, cross_origin), 401, "unauthorized"
        )
        with installation.access.uow() as store:
            assert store.get("sessions", session)["state"] == "active"
        with tls_client(base, "DELETE", test_http.PATH, logout) as response:
            assert response.status == 204
        with installation.access.uow() as store:
            assert store.get("sessions", session)["state"] == "revoked"
        test_http.assert_problem(
            tls_client(base, "DELETE", test_http.PATH, logout), 401, "unauthorized"
        )
