"""HTTP translation of the results of the same photograph (API-005, EPIC-070)."""

from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.comparing import PhotoComparison
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .http import ERRORS, Caller

RESULT = {
    "lotName": "lot_name", "photo": "photo", "isCurrent": "is_current", "standing": "standing",
    "folderMissing": "missing", "errorMeters": "error_m", "errorMostMeters": "error_most_m",
    "orthophoto": "orthophoto", "pixelMeters": "pixel_m", "inliers": "inliers",
    "points": "points", "reference": "reference", "provider": "provider", "acquired": "acquired",
    "matcher": "matcher", "fromCurrentMeters": "from_current_m",
}  # fmt: skip
EVENT = {
    "kind": "kind", "lotName": "lot_name", "photo": "photo", "by": "by", "state": "state",
    "errorMeters": "error_m", "fileSha256": "file_sha256",
}  # fmt: skip


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo: str = Field(min_length=1, max_length=300)
    chosen: bool
    seen: int | None


def _named(row: Record, names: dict[str, str]) -> dict[str, Any]:
    return {"lotId": str(row["lot_id"]), **{told: row[name] for told, name in names.items()}}


def comparison_view(found: Record) -> dict[str, Any]:
    last = found["choice"]
    return {
        "why": found["why"],
        "results": [
            _named(r, RESULT) | {"endedAt": r["ended_at"].isoformat()} for r in found["results"]
        ],
        "choice": last
        and {
            "number": last["number"],
            "chosen": last["chosen"],
            "lotId": str(last["lot_id"]),
            "photo": last["photo"],
            "by": last["person"],
            "at": last["at"].isoformat(),
        },
        "history": [_named(e, EVENT) | {"at": e["at"].isoformat()} for e in found["history"]],
    }


def register(app: FastAPI, photos: PhotoComparison, web: WebResponses) -> None:
    def answer(operation: Callable[[], Record]) -> Response:
        headers = web.headers()
        try:
            return JSONResponse({"data": comparison_view(operation())}, headers=headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except LotError as error:
            told = error.code if error.code == "choice_changed" else error.detail
            return _problem(error.public, headers, ERRORS, detail=told)

    def results(request: Request, lotId: UUID, name: str) -> Response:
        return answer(lambda: photos.photo(Caller(request, False), lotId, name))

    def choose(
        request: Request,
        lotId: UUID,
        body: Choice,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> Response:
        return answer(lambda: photos.choose(Caller(request, True), lotId, key, body.model_dump()))

    path = "/api/v1/lots/{lotId}/"
    app.add_api_route(
        path + "photo-results",
        results,
        methods=["GET"],
        operation_id="get_lots_lotid_photo_results",
    )
    app.add_api_route(
        path + "photo-choice",
        choose,
        methods=["POST"],
        operation_id="post_lots_lotid_photo_choice",
    )
