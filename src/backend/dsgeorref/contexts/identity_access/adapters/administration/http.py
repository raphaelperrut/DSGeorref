"""HTTP translation of POST /admin/drain and GET /admin/audit (OpenAPI 2.6.0, API-010)."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import (
    _credential,
    _problem,
    _provenance,
    _single_header,
)
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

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


class DrainBody(BaseModel):
    # Types are checked by the domain command; extra fields are rejected here.
    model_config = ConfigDict(extra="forbid")
    deadlineSeconds: Any
    reason: Any = None


def register(app: FastAPI, controls: Any, web: WebResponses) -> None:
    def respond(status: int, operation: Any) -> JSONResponse:
        headers = web.headers()
        try:
            data = operation()
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        return JSONResponse(data, status_code=status, headers=headers)

    def drain(request: Request, body: DrainBody) -> JSONResponse:
        def execute() -> dict[str, Any]:
            secret, kind = _credential(request)
            key = _single_header(request, "Idempotency-Key", "validation_failed")
            provenance = _provenance(request, "forbidden") if kind == "session" else None
            return {
                "data": controls.drain(
                    secret, kind, provenance, key, body.deadlineSeconds, body.reason
                )
            }

        return respond(202, execute)

    def audit(
        request: Request,
        after: datetime | None = None,
        actorId: UUID | None = None,
        action: str | None = None,
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> JSONResponse:
        def execute() -> dict[str, Any]:
            secret, kind = _credential(request)
            page: dict[str, Any] = controls.audit(
                secret, kind, after=after, actor=actorId, action=action, cursor=cursor, limit=limit
            )
            return page

        return respond(200, execute)

    app.add_api_route(
        "/api/v1/admin/drain",
        drain,
        methods=["POST"],
        status_code=202,
        operation_id="post_admin_drain",
    )
    app.add_api_route(
        "/api/v1/admin/audit",
        audit,
        methods=["GET"],
        status_code=200,
        operation_id="get_admin_audit",
    )
