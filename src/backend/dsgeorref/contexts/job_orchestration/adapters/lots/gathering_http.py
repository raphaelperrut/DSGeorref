"""HTTP translation of the files of the marked lots (API-005, EPIC-070 Lote 2)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.job_orchestration.application.lots.gathering import Gathered, LotGathering
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .delivery import zipped
from .http import Caller
from .results_http import _answer, _attached

MOST = 100
Lots = Annotated[list[UUID], Query(alias="lot", min_length=1, max_length=MOST)]
Photos = Literal["best", "all"]


def gathered_view(found: Gathered) -> dict[str, Any]:
    return {
        "photos": found.photos,
        "repeated": found.repeated,
        "files": [
            {
                "lotId": f.lot_id and str(f.lot_id),
                "name": f.name,
                "target": f.target,
                "sizeBytes": f.size,
            }
            for f in found.files
        ],
    }


def register(app: FastAPI, lots: LotGathering, web: WebResponses) -> None:
    def told(request: Request, lot: Lots, photos: Photos = "best") -> Response:
        def answered(headers: dict[str, str]) -> Response:
            found = lots.gather(Caller(request, False), lot, best=photos == "best")
            return JSONResponse({"data": gathered_view(found)}, headers=headers)

        return _answer(web, answered)

    def whole(request: Request, lot: Lots, photos: Photos = "best") -> Response:
        def sent(headers: dict[str, str]) -> Response:
            found = lots.gather(Caller(request, False), lot, best=photos == "best")
            named = _attached(headers, f"lotes {datetime.now():%Y-%m-%d}.zip")
            items = [(f.target, f.content) for f in found.files]
            return StreamingResponse(zipped(items), headers=named, media_type="application/zip")

        return _answer(web, sent)

    def table(request: Request, lot: Lots, photos: Photos = "best") -> Response:
        def sent(headers: dict[str, str]) -> Response:
            found = lots.gather(Caller(request, False), lot, best=photos == "best")
            only = next(f for f in found.files if f.lot_id is None)
            named = _attached(headers, only.name)
            return Response(only.content, media_type="text/csv; charset=utf-8", headers=named)

        return _answer(web, sent)

    path = "/api/v1/lot-history/delivery"
    for end, handler, name in (
        ("", told, ""),
        ("/zip", whole, "_zip"),
        ("/table", table, "_table"),
    ):
        operation = f"get_lot_history_delivery{name}"
        app.add_api_route(path + end, handler, methods=["GET"], operation_id=operation)
