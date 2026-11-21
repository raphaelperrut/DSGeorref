"""HTTP translation for API-002 projects and API-003 workspace/assets (OpenAPI 2.6.0)."""

import base64
import binascii
import re
from collections.abc import Callable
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
from dsgeorref.contexts.project_workspace.application.catalog.assets import asset_view
from dsgeorref.contexts.project_workspace.application.catalog.ports import Credential
from dsgeorref.contexts.project_workspace.application.catalog.projects import view
from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError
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
REVISION = re.compile(r'"([1-9][0-9]{0,9})"')
Limit = Annotated[int, Query(ge=1, le=200)]


class ProjectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Any = None
    description: Any = None


class AssetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspaceEntryId: Any
    expectedSha256: Any = None


def _caller(request: Request, mutation: bool) -> Credential:
    secret, kind = _credential(request)
    provenance = _provenance(request, "forbidden") if mutation and kind == "session" else None
    return Credential(secret, kind, provenance)


def _key(request: Request) -> str:
    return _single_header(request, "Idempotency-Key", "validation_failed")


def _cursor(value: str | None) -> tuple[datetime, UUID] | None:
    if value is None:
        return None
    try:
        stamp, _, ident = (
            base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode().partition("|")
        )
        return datetime.fromisoformat(stamp), UUID(ident)
    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise CatalogError("invalid_input") from error


def _next(rows: list[dict], limit: int) -> str | None:
    if len(rows) < limit:
        return None
    last = rows[-1]
    raw = f"{last['created_at'].isoformat()}|{last['id']}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Routes:
    def __init__(self, runtime: Any, web: WebResponses) -> None:
        self.projects, self.workspace, self.web = runtime.projects, runtime.workspace, web

    def respond(self, status: int, operation: Callable[[], Any]) -> JSONResponse:
        headers = self.web.headers()
        try:
            data = operation()
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except CatalogError as error:
            return _problem(error.public, headers, ERRORS)
        return JSONResponse(data, status_code=status, headers=headers)

    def list_projects(self, request: Request, cursor: str | None = None, limit: Limit = 100):
        def run():
            rows = self.projects.list(_caller(request, False), _cursor(cursor), limit)
            page = {"limit": limit, "nextCursor": _next(rows, limit)}
            return {"items": [view(row) for row in rows], "page": page}

        return self.respond(200, run)

    def create_project(self, request: Request, body: ProjectBody):
        return self.respond(
            201,
            lambda: {
                "data": view(
                    self.projects.create(
                        _caller(request, True), _key(request), body.name, body.description
                    )
                )
            },
        )

    def read_project(self, request: Request, projectId: UUID):
        return self.respond(
            200, lambda: {"data": view(self.projects.get(_caller(request, False), projectId))}
        )

    def update_project(self, request: Request, projectId: UUID, body: ProjectBody):
        def run():
            match = REVISION.fullmatch(_single_header(request, "If-Match", "precondition_failed"))
            if match is None:
                raise Denied("precondition_failed")
            changes = body.model_dump(exclude_unset=True)
            row = self.projects.update(
                _caller(request, True), projectId, _key(request), int(match[1]), changes
            )
            return {"data": view(row)}

        return self.respond(200, run)

    def list_roots(self, request: Request):
        def run():
            rows = self.workspace.roots(_caller(request, False))
            items = [
                {
                    "rootId": str(r["id"]),
                    "name": r["name"],
                    "readOnly": r["read_only"],
                    "capabilities": list(r["capabilities"]),
                }
                for r in rows
            ]
            return {"items": items, "page": {"limit": max(1, len(items)), "nextCursor": None}}

        return self.respond(200, run)

    def list_entries(
        self,
        request: Request,
        rootId: UUID,
        parentId: str | None = None,
        cursor: str | None = None,
        limit: Limit = 100,
    ):
        def run():
            entries, following = self.workspace.entries(
                _caller(request, False), rootId, parentId, cursor, limit
            )
            items = [
                {
                    "entryId": e.entry_id,
                    "rootId": str(rootId),
                    "parentId": e.parent_id,
                    "name": e.name,
                    "kind": e.kind,
                    "sizeBytes": e.size_bytes,
                    "mediaType": None,
                }
                for e in entries
            ]
            return {"items": items, "page": {"limit": limit, "nextCursor": following}}

        return self.respond(200, run)

    def create_asset(self, request: Request, projectId: UUID, body: AssetBody):
        return self.respond(
            201,
            lambda: {
                "data": asset_view(
                    self.workspace.register(
                        _caller(request, True),
                        projectId,
                        _key(request),
                        body.workspaceEntryId,
                        body.expectedSha256,
                    )
                )
            },
        )

    def read_asset(self, request: Request, assetId: UUID):
        return self.respond(
            200,
            lambda: {"data": asset_view(self.workspace.asset(_caller(request, False), assetId))},
        )


def register(app: FastAPI, runtime: Any, web: WebResponses) -> None:
    routes = Routes(runtime, web)
    for path, method, handler, status, operation in (
        ("/projects", "GET", routes.list_projects, 200, "get_projects"),
        ("/projects", "POST", routes.create_project, 201, "post_projects"),
        ("/projects/{projectId}", "GET", routes.read_project, 200, "get_projects_projectid"),
        ("/projects/{projectId}", "PATCH", routes.update_project, 200, "patch_projects_projectid"),
        ("/workspace/roots", "GET", routes.list_roots, 200, "get_workspace_roots"),
        ("/workspace/entries", "GET", routes.list_entries, 200, "get_workspace_entries"),
        (
            "/projects/{projectId}/assets",
            "POST",
            routes.create_asset,
            201,
            "post_projects_projectid_assets",
        ),
        ("/assets/{assetId}", "GET", routes.read_asset, 200, "get_assets_assetid"),
    ):
        app.add_api_route(
            "/api/v1" + path, handler, methods=[method], status_code=status, operation_id=operation
        )
