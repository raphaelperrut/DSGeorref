"""HTTP translation of the own account and of the accounts (OpenAPI 2.21.0, EPIC-031)."""

from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.people import Caller, People
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .http import _credential, _problem, _provenance, _single_header
from .web import WebResponses

# HTTP status per problem code, not a credential
ERRORS = {
    "validation_failed": 422,
    "password_policy_failed": 422,  # nosec B105
    "unauthorized": 401,
    "invalid_credentials": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "rate_limited": 429,
    "account_locked": 429,
    "internal_error": 500,
}

_RESET = "post_admin_accounts_accountid_password"  # nosec B105


class PasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    currentPassword: Annotated[str, Field(repr=False)]
    newPassword: Annotated[str, Field(min_length=12, repr=False)]


class EmailBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inpeEmail: str | None


class AccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    displayName: str


def reading(request: Request) -> Caller:
    return Caller(*_credential(request))


def changing(request: Request) -> Caller:
    """A change comes from the server's own pages and carries its key."""
    secret, kind = _credential(request)
    key = _single_header(request, "Idempotency-Key", "validation_failed")
    if not 16 <= len(key) <= 128 or not key.strip():
        raise Denied("validation_failed")
    provenance = _provenance(request, "forbidden") if kind == "session" else None
    return Caller(secret, kind, provenance, key)


def register(app: FastAPI, people: People, web: WebResponses) -> None:
    def answer(operation: Callable[[], Any], status: int = 200) -> Response:
        headers = web.headers()
        try:
            data = operation()
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        if status == 204:
            return Response(status_code=204, headers=headers)
        return JSONResponse(data, status_code=status, headers=headers)

    def me(request: Request) -> Response:
        return answer(lambda: {"data": people.me(reading(request))})

    def password(request: Request, body: PasswordBody) -> Response:
        return answer(
            lambda: people.change_password(
                changing(request), body.currentPassword, body.newPassword
            ),
            204,
        )

    def email(request: Request, body: EmailBody) -> Response:
        return answer(lambda: {"data": people.set_email(changing(request), body.inpeEmail)})

    def accounts(request: Request) -> Response:
        def listed() -> dict[str, Any]:
            items = people.accounts(reading(request))
            return {"items": items, "page": {"limit": max(1, len(items)), "nextCursor": None}}

        return answer(listed)

    def create(request: Request, body: AccountBody) -> Response:
        return answer(
            lambda: {"data": people.create(changing(request), body.username, body.displayName)},
            201,
        )

    def reset(request: Request, accountId: UUID) -> Response:
        return answer(lambda: {"data": people.reset(changing(request), accountId)})

    routes = (
        ("GET", "/auth/session", me, 200, "get_auth_session"),
        ("PUT", "/auth/password", password, 204, "put_auth_password"),
        ("PUT", "/auth/account", email, 200, "put_auth_account"),
        ("GET", "/admin/accounts", accounts, 200, "get_admin_accounts"),
        ("POST", "/admin/accounts", create, 201, "post_admin_accounts"),
        ("POST", "/admin/accounts/{accountId}/password", reset, 200, _RESET),
    )
    for method, path, handler, status, operation in routes:
        app.add_api_route(
            "/api/v1" + path,
            handler,
            methods=[method],
            status_code=status,
            operation_id=operation,
        )
