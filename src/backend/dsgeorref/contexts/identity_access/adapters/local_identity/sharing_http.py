"""HTTP translation of who sees and works in a project (OpenAPI 2.23.0, EPIC-033)."""

from collections.abc import Callable
from typing import Any, Literal
from uuid import UUID

from dsgeorref.contexts.identity_access.application.local_identity.sharing import Sharing
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from .http import _problem
from .people_http import ERRORS, changing, reading
from .web import WebResponses


class MemberChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    userId: UUID
    role: Literal["editor", "viewer"]


class AccessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visibility: Literal["public", "private"]
    members: list[MemberChoice]


def register(app: FastAPI, sharing: Sharing, web: WebResponses) -> None:
    def answer(operation: Callable[[], Any]) -> JSONResponse:
        headers = web.headers()
        try:
            return JSONResponse(operation(), headers=headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)

    def people(request: Request) -> JSONResponse:
        def listed() -> dict[str, Any]:
            items = sharing.people(reading(request))
            return {"items": items, "page": {"limit": max(1, len(items)), "nextCursor": None}}

        return answer(listed)

    def view(request: Request, projectId: UUID) -> JSONResponse:
        return answer(lambda: {"data": sharing.view(reading(request), projectId)})

    def change(request: Request, projectId: UUID, body: AccessBody) -> JSONResponse:
        chosen = [(member.userId, member.role) for member in body.members]
        return answer(
            lambda: {"data": sharing.change(changing(request), projectId, body.visibility, chosen)}
        )

    for method, path, handler, operation in (
        ("GET", "/people", people, "get_people"),
        ("GET", "/projects/{projectId}/access", view, "get_projects_projectid_access"),
        ("PUT", "/projects/{projectId}/access", change, "put_projects_projectid_access"),
    ):
        app.add_api_route("/api/v1" + path, handler, methods=[method], operation_id=operation)
