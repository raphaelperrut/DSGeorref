"""HTTP translation of the review of the photos of a lot (API-005, EPIC-035, EPIC-064)."""

from collections.abc import Callable
from typing import Annotated, Any, Literal
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from dsgeorref.contexts.job_orchestration.application.lots.reviewing import LotReviews
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .http import ERRORS, Caller


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo: str = Field(min_length=1, max_length=300)
    decision: Literal["approved", "refused"]
    seen: int | None


def review_view(row: Record | None) -> dict[str, Any] | None:
    return row and {
        "decision": row["decision"],
        "by": row["reviewer"],
        "at": row["at"].isoformat(),
        "number": row["number"],
    }


def _queued(row: Record) -> dict[str, Any]:
    return {
        "name": row["name"],
        "doubts": row["doubts"],
        "urgency": row["urgency"],
        "neighboursMeters": row["neighbours_m"],
        "review": review_view(row["review"]),
    }


def register(app: FastAPI, reviews: LotReviews, web: WebResponses) -> None:
    def answer(operation: Callable[[], Any]) -> Response:
        headers = web.headers()
        try:
            found = operation()
            if isinstance(found, bytes):
                # the address has the version of the image: the same address, the same image
                kept = headers | {"Cache-Control": "private, max-age=86400"}
                return Response(found, media_type="image/jpeg", headers=kept)
            return JSONResponse({"data": found}, headers=headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except LotError as error:
            told = error.code if error.code == "review_changed" else error.detail
            return _problem(error.public, headers, ERRORS, detail=told)

    def queue(request: Request, lotId: UUID) -> Response:
        def told() -> dict[str, Any]:
            found = reviews.queue(Caller(request, False), lotId)
            return {"photos": [_queued(r) for r in found["photos"]], "folder": found["folder"]}

        return answer(told)

    def decide(
        request: Request,
        lotId: UUID,
        body: Decision,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> Response:
        return answer(
            lambda: review_view(
                reviews.decide(Caller(request, True), lotId, key, body.model_dump())
            )
        )

    def ground(request: Request, lotId: UUID, name: str) -> Response:
        def told() -> dict[str, Any]:
            found = reviews.ground(Caller(request, False), lotId, name)
            image = found["image"]
            return {
                "image": image and {k: image[k] for k in ("extent", "version")},
                "imageComing": found["coming"],
            }

        return answer(told)

    def ground_image(request: Request, lotId: UUID, name: str) -> Response:
        return answer(
            lambda: reviews.ground_image(Caller(request, False), lotId, name).read_bytes()
        )

    path = "/api/v1/lots/{lotId}/review"
    app.add_api_route(path, queue, methods=["GET"], operation_id="get_lots_lotid_review")
    app.add_api_route(path, decide, methods=["POST"], operation_id="post_lots_lotid_review")
    app.add_api_route(
        path + "-ground", ground, methods=["GET"], operation_id="get_lots_lotid_review_ground"
    )
    app.add_api_route(
        path + "-image", ground_image, methods=["GET"], operation_id="get_lots_lotid_review_image"
    )
