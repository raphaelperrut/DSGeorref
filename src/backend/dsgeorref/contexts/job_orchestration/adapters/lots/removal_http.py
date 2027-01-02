"""HTTP translation of deleting a lot (API-005, EPIC-113 Lote 6)."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.removal import Removal
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .http import ERRORS, Caller


def register(app: FastAPI, removal: Removal, web: WebResponses) -> None:
    def answer(operation: Callable[[], dict[str, Any]]) -> JSONResponse:
        headers = web.headers()
        try:
            return JSONResponse({"data": operation()}, headers=headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except LotError as error:
            told = error.code if error.code == "lots_in_progress" else error.detail
            return _problem(error.public, headers, ERRORS, detail=told)

    def files(request: Request, lotId: UUID) -> JSONResponse:
        def told() -> dict[str, Any]:
            found = removal.files(Caller(request, False), lotId)
            return {"path": found["path"], "sizeBytes": found["bytes"],
                    "keptBytes": found["kept"]}  # fmt: skip

        return answer(told)

    # `files` is the choice of the person; without it only the lot leaves the screens
    def delete(request: Request, lotId: UUID, files: bool = False) -> JSONResponse:
        return answer(
            lambda: {"filesLeft": not removal.lot(Caller(request, True), lotId, files=files)}
        )

    app.add_api_route(
        "/api/v1/lots/{lotId}/files", files, methods=["GET"], operation_id="get_lots_lotid_files"
    )
    app.add_api_route(
        "/api/v1/lots/{lotId}", delete, methods=["DELETE"], operation_id="delete_lots_lotid"
    )
