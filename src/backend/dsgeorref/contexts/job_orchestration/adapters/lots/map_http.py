"""HTTP translation of the map of a lot (API-005, EPIC-032)."""

from collections.abc import Callable
from typing import Any, Literal
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.mapping import LotMaps
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from .http import ERRORS, Caller


def map_view(found: Record) -> dict[str, Any]:
    image = found["image"]
    return {
        "area": found["area"],
        "photos": found["photos"],
        "withoutPlace": found["without_place"],
        "image": image
        and {"source": image["source"], "extent": image["extent"], "version": image["version"]},
        "imageComing": found["coming"],
    }


def register(app: FastAPI, maps: LotMaps, web: WebResponses) -> None:
    def answer(operation: Callable[[dict[str, str]], Response]) -> Response:
        headers = web.headers()
        try:
            return operation(headers)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except LotError as error:
            return _problem(error.public, headers, ERRORS, detail=error.detail)

    def look(request: Request, lotId: UUID) -> Response:
        return answer(
            lambda headers: JSONResponse(
                {"data": map_view(maps.look(Caller(request, False), lotId))}, headers=headers
            )
        )

    def searched(request: Request, lotId: UUID) -> Response:
        return answer(
            lambda headers: JSONResponse(
                {"data": maps.searched(Caller(request, False), lotId)}, headers=headers
            )
        )

    def image(request: Request, lotId: UUID, source: Literal["landsat", "cbers"]) -> Response:
        return answer(
            lambda headers: Response(
                maps.image(Caller(request, False), lotId, source).read_bytes(),
                media_type="image/jpeg",
                # the address has the version of the image: the same address, the same image
                headers=headers | {"Cache-Control": "private, max-age=86400"},
            )
        )

    for path, handler, operation in (
        ("/lots/{lotId}/map", look, "get_lots_lotid_map"),
        ("/lots/{lotId}/search", searched, "get_lots_lotid_search"),
        ("/lots/{lotId}/map-image", image, "get_lots_lotid_map_image"),
    ):
        app.add_api_route("/api/v1" + path, handler, methods=["GET"], operation_id=operation)
