"""HTTP translation of the folder chosen in the server's own window (API-005, EPIC-032)."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.ports import LotAuthorizer
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .http import ERRORS, Caller

Choose = Callable[[dict[str, Any]], str | None]


def register(app: FastAPI, access: LotAuthorizer, choose: Choose, web: WebResponses) -> None:
    def dialog(request: Request, projectId: UUID) -> JSONResponse:
        headers = web.headers()
        try:
            access.authorize(Caller(request, True), "lot:create", projectId, mutation=True)
            chosen = choose(dict(request.scope))
            return JSONResponse({"data": {"path": chosen}}, headers=headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except LotError as error:
            return _problem(error.public, headers, ERRORS, detail=error.detail)

    app.add_api_route(
        "/api/v1/projects/{projectId}/folder-dialog",
        dialog,
        methods=["POST"],
        operation_id="post_projects_projectid_folder_dialog",
    )
