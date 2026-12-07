"""HTTP translation of API-004 ProcessingPlan and capabilities (EPIC-029 Lote 4)."""

import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import (
    _credential,
    _problem,
    _provenance,
    _single_header,
)
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ...application.plans.errors import ApiError
from ...application.plans.requests import plan_view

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


class PlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assetIds: Any
    profileIds: Any = None
    providerPolicy: Any = None


class PreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hardwareProfile: Any = None
    includeProviderSearch: Any = False


def _explained(error: ApiError, headers: dict[str, str]) -> JSONResponse:
    """The Problem, with the reason in `detail` (why a plan could not be planned)."""
    problem = _problem(error.code, headers, ERRORS)
    if error.detail is None:
        return problem
    body = {**json.loads(bytes(problem.body)), "detail": error.detail}
    return JSONResponse(
        body, problem.status_code, headers=headers, media_type="application/problem+json"
    )


class Caller:
    def __init__(self, request: Request, mutation: bool) -> None:
        self.secret, self.kind = _credential(request)
        mutating = mutation and self.kind == "session"
        self.request = _provenance(request, "forbidden") if mutating else None


class Routes:
    def __init__(self, runtime: Any, web: WebResponses) -> None:
        self.plans, self.web = runtime.plans, web

    def respond(self, status: int, operation: Callable[[], Any]) -> JSONResponse:
        headers = self.web.headers()
        try:
            data = operation()
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except ApiError as error:
            return _explained(error, headers)
        return JSONResponse(data, status_code=status, headers=headers)

    def create(self, request: Request, projectId: UUID, body: PlanBody) -> JSONResponse:
        def run() -> dict[str, Any]:
            key = _single_header(request, "Idempotency-Key", "validation_failed")
            plan = self.plans.create(Caller(request, True), key, projectId, body.model_dump())
            return {"data": plan_view(plan)}

        return self.respond(201, run)

    def read(self, request: Request, planId: UUID) -> JSONResponse:
        return self.respond(
            200, lambda: {"data": plan_view(self.plans.get(Caller(request, False), planId))}
        )

    def preview(self, request: Request, planId: UUID, body: PreviewBody) -> JSONResponse:
        def run() -> dict[str, Any]:
            key = _single_header(request, "Idempotency-Key", "validation_failed")
            data = self.plans.preview(Caller(request, True), key, planId, body.model_dump())
            return {"data": data}

        return self.respond(202, run)

    def capabilities(self, request: Request) -> JSONResponse:
        def run() -> dict[str, Any]:
            items = self.plans.capabilities(Caller(request, False))
            return {"items": items, "page": {"limit": max(1, len(items)), "nextCursor": None}}

        return self.respond(200, run)


def register(app: FastAPI, runtime: Any, web: WebResponses) -> None:
    routes = Routes(runtime, web)
    for path, method, handler, status, operation in (
        (
            "/projects/{projectId}/processing-plans",
            "POST",
            routes.create,
            201,
            "post_projects_projectid_processing_plans",
        ),
        ("/processing-plans/{planId}", "GET", routes.read, 200, "get_processing_plans_planid"),
        ("/capabilities", "GET", routes.capabilities, 200, "get_capabilities"),
        (
            "/processing-plans/{planId}/preview",
            "POST",
            routes.preview,
            202,
            "post_processing_plans_planid_preview",
        ),
    ):
        app.add_api_route(
            "/api/v1" + path, handler, methods=[method], status_code=status, operation_id=operation
        )
