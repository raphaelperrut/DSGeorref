"""HTTP translation of GET /admin/resources (OpenAPI 2.6.0, API-010, ResourceSnapshot)."""

from dataclasses import dataclass
from typing import Any

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _credential, _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

ERRORS = {
    "validation_failed": 422,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "precondition_failed": 412,
    "rate_limited": 429,
    "internal_error": 500,
}
# A recent snapshot is reused, so repeated reads do not re-run the probe.
MAX_AGE_SECONDS = 60


@dataclass(frozen=True)
class Caller:
    secret: str
    kind: str


def register(app: FastAPI, runtime: Any, web: WebResponses) -> None:
    def resources(request: Request) -> JSONResponse:
        headers = web.headers()
        try:
            secret, kind = _credential(request)
            runtime.authorizer.authorize(Caller(secret, kind))
            report = runtime.preflight.current(MAX_AGE_SECONDS)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except Exception:
            # Probe or storage failure: nothing partial is returned.
            return _problem("internal_error", headers, ERRORS)
        return JSONResponse({"data": report["resources"]}, status_code=200, headers=headers)

    app.add_api_route(
        "/api/v1/admin/resources",
        resources,
        methods=["GET"],
        status_code=200,
        operation_id="get_admin_resources",
    )
