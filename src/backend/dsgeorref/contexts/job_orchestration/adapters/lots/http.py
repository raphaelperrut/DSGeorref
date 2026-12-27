"""HTTP translation of the queue of lots (OpenAPI 2.22.0, API-005; EPIC-113 Lote 3)."""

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
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from dsgeorref.contexts.job_orchestration.application.lots.service import Lots
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

ERRORS = {
    "validation_failed": 422,
    "lot_refused": 422,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "rate_limited": 429,
    "internal_error": 500,
}


class LotBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Any
    folderEntryId: Any
    gsdMeters: Any
    decade: Any
    photoType: Any


class Caller:
    """The credential as the workspace and the jobs read it."""

    def __init__(self, request: Request, mutation: bool) -> None:
        self.secret, self.kind = _credential(request)
        guarded = mutation and self.kind == "session"
        self.request = _provenance(request, "forbidden") if guarded else None


def lot_view(lot: Record) -> dict[str, Any]:
    progress, left = lot["progress"], lot["remaining"]
    times = {name: lot[name].isoformat() if lot[name] else None for name in
             ("created_at", "started_at", "finished_at")}  # fmt: skip
    return {
        "lotId": str(lot["id"]),
        "projectId": str(lot["project_id"]),
        "name": lot["name"],
        "photos": lot["photos"],
        "gsdMeters": lot["gsd_m"],
        "decade": lot["decade"],
        "photoType": lot["photo_type"],
        "state": lot["state"],
        "position": lot["position"],
        "cancelRequested": lot["cancel_requested"],
        "stage": progress.get("stage"),
        "stages": [
            {"stage": s["stage"], "startedAt": s["startedAt"], "finishedAt": s.get("finishedAt")}
            for s in lot["stages"]
        ],
        "round": progress.get("round"),
        "done": progress.get("done"),
        "total": progress.get("total"),
        "graphicsCard": bool(progress.get("gpu")),
        "photosPositioned": lot["positioned"],
        "photosDelivered": lot["delivered"],
        "remainingSeconds": left["seconds"] if left else None,
        "remainingBasis": left["basis"] if left else None,
        "failureCode": lot["failure_code"],
        "failureText": lot["failure_text"],
        "createdAt": times["created_at"],
        "startedAt": times["started_at"],
        "finishedAt": times["finished_at"],
    }


def place_view(place: Record) -> dict[str, Any]:
    """A lot of someone else's project says only that the place is taken."""
    lot = place["lot"]
    return {
        "state": place["state"],
        "position": place["position"],
        "lotId": str(lot["id"]) if lot else None,
        "lotName": lot["name"] if lot else None,
        "projectId": str(lot["project_id"]) if lot else None,
        "projectName": place["project_name"],
        "photos": place["photos"],
    }


def register(app: FastAPI, lots: Lots, web: WebResponses) -> None:
    def answer(operation: Callable[[], Any], status: int = 200) -> JSONResponse:
        headers = web.headers()
        try:
            return JSONResponse(operation(), status_code=status, headers=headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except LotError as error:
            return _problem(error.public, headers, ERRORS, detail=error.detail)

    def key(request: Request) -> str:
        return _single_header(request, "Idempotency-Key", "validation_failed")

    def paged(items: list[dict[str, Any]]) -> dict[str, Any]:
        return {"items": items, "page": {"limit": max(1, len(items)), "nextCursor": None}}

    def create(request: Request, projectId: UUID, body: LotBody) -> JSONResponse:
        given = {"name": body.name, "folder_entry": body.folderEntryId, "gsd_m": body.gsdMeters,
                 "decade": body.decade, "photo_type": body.photoType}  # fmt: skip

        def made() -> dict[str, Any]:
            return {
                "data": lot_view(lots.create(Caller(request, True), projectId, key(request), given))
            }

        return answer(made, 201)

    def listed(request: Request, projectId: UUID) -> JSONResponse:
        return answer(
            lambda: paged([lot_view(x) for x in lots.of_project(Caller(request, False), projectId)])
        )

    def read(request: Request, lotId: UUID) -> JSONResponse:
        return answer(lambda: {"data": lot_view(lots.get(Caller(request, False), lotId))})

    def cancel(request: Request, lotId: UUID) -> JSONResponse:
        return answer(
            lambda: {"data": lot_view(lots.cancel(Caller(request, True), lotId, key(request)))}
        )

    def resume(request: Request, lotId: UUID) -> JSONResponse:
        return answer(
            lambda: {"data": lot_view(lots.resume(Caller(request, True), lotId, key(request)))}
        )

    def queue(request: Request) -> JSONResponse:
        return answer(lambda: paged([place_view(p) for p in lots.queue(Caller(request, False))]))

    for method, path, handler, status, operation in (
        ("POST", "/projects/{projectId}/lots", create, 201, "post_projects_projectid_lots"),
        ("GET", "/projects/{projectId}/lots", listed, 200, "get_projects_projectid_lots"),
        ("GET", "/lots/{lotId}", read, 200, "get_lots_lotid"),
        ("POST", "/lots/{lotId}/cancel", cancel, 200, "post_lots_lotid_cancel"),
        ("POST", "/lots/{lotId}/resume", resume, 200, "post_lots_lotid_resume"),
        ("GET", "/lot-queue", queue, 200, "get_lot_queue"),
    ):
        app.add_api_route(
            "/api/v1" + path, handler, methods=[method], status_code=status, operation_id=operation
        )
