"""HTTP translation of what finished lots delivered (API-005, EPIC-034)."""

import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any
from urllib.parse import quote
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.http import _problem
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from dsgeorref.contexts.job_orchestration.application.lots.results import HEAT, LotResults
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from .delivery import zipped
from .http import ERRORS, Caller
from .review_http import review_view

PHOTO = {
    "name": "name", "state": "state", "file": "file", "path": "path", "original": "original",
    "originalPath": "original_path", "reason": "reason", "date": "date", "errorMeters": "error_m",
    "errorMostMeters": "error_most_m", "orthophoto": "orthophoto", "pixelMeters": "pixel_m",
    "inliers": "inliers", "points": "points", "reliefMeters": "relief_m",
    "neighboursMeters": "neighbours_m", "reference": "reference", "provider": "provider",
    "acquired": "acquired", "matcher": "matcher", "leansOn": "leans_on",
}  # fmt: skip

# A page that comes from the folder of a lot is shown inside the screens, and reaches nothing of
# them: no session, no API and no address out of it.
ALONE = {
    "X-Frame-Options": "SAMEORIGIN",
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; frame-ancestors 'self'; sandbox allow-scripts",
}


def origin_view(origin: Record | None) -> dict[str, Any] | None:
    """Of a lot kept before its folder was gone, nobody may have told where a photo came from."""
    if origin is None:
        return None
    links = ("step", "role", "name", "version", "sha256", "origin", "license")
    return {
        "links": [{k: link[k] for k in links} for link in origin["links"]],
        "matching": origin["matching"],
        "madeAt": origin["at"],
        "program": origin["program"],
    }


def current_view(found: Record | None) -> dict[str, Any] | None:
    return found and {
        "isCurrent": found["is_current"],
        "why": found["why"],
        "total": found["total"],
        "lotId": found["lot_id"] and str(found["lot_id"]),
        "lotName": found["lot_name"],
        "photo": found["photo"],
    }


def deformation_view(photo: Record) -> dict[str, Any] | None:
    """Of a lot of before the heat map, nothing was measured (EPIC-038, ADR-094)."""
    if photo.get("stretch_pct") is None:
        return None
    return {
        "overLimit": bool(photo["warped"]),
        "stretchPercent": photo["stretch_pct"],
        "worstMeters": photo["worst_m"],
        "unmeasuredPercent": photo["unmeasured_pct"],
    }


def photo_view(photo: Record) -> dict[str, Any]:
    return {
        **{told: photo[name] for told, name in PHOTO.items()},
        **({"state": "none", "reason": None} if photo["state"] == "refused" else {}),
        "review": review_view(photo["review"]),
        "origin": origin_view(photo.get("origin")),
        "current": current_view(photo["current"]),
        "deformation": deformation_view(photo),
    }


def _files(rows: Sequence[tuple[str, int]]) -> list[dict[str, Any]]:
    return [{"name": name, "sizeBytes": size} for name, size in rows]


def files_view(found: Record) -> dict[str, Any]:
    came = found["originals"]
    return {
        "path": found["path"],
        "files": _files(found["files"]),
        "originalsPath": came["path"],
        "originals": _files(came["files"]),
    }


def _attached(headers: Mapping[str, str], name: str) -> dict[str, str]:
    plain = re.sub(r"[^A-Za-z0-9._ -]", "_", name)
    told = f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"
    return {**headers, "Content-Disposition": told, "Cache-Control": "private, no-store"}


def _answer(web: WebResponses, operation: Callable[[dict[str, str]], Response]) -> Response:
    headers = web.headers()
    try:
        return operation(headers)
    except Denied as error:
        return _problem(error.code, headers, ERRORS)
    except LotError as error:
        return _problem(error.public, headers, ERRORS, detail=error.detail)


def _add(app: FastAPI, *routes: tuple[str, Callable[..., Response], str]) -> None:
    for path, handler, operation in routes:
        app.add_api_route("/api/v1" + path, handler, methods=["GET"], operation_id=operation)


def _told(app: FastAPI, results: LotResults, web: WebResponses) -> None:
    answer = partial(_answer, web)

    def photos(request: Request, lotId: UUID) -> Response:
        def answered(headers: dict[str, str]) -> Response:
            found = results.photos(Caller(request, False), lotId)
            told = found and {
                "format": found["format"],
                "folderMissing": found["missing"],
                "heatMap": found["heat_map"],
                "photos": [photo_view(p) for p in found["photos"]],
            }
            return JSONResponse({"data": told}, headers=headers)

        return answer(answered)

    def files(request: Request, lotId: UUID) -> Response:
        return answer(
            lambda headers: JSONResponse(
                {"data": files_view(results.files(Caller(request, False), lotId))}, headers=headers
            )
        )

    _add(
        app,
        ("/lots/{lotId}/result", photos, "get_lots_lotid_result"),
        ("/lots/{lotId}/delivery", files, "get_lots_lotid_delivery"),
    )


def _sent(app: FastAPI, results: LotResults, web: WebResponses) -> None:
    answer = partial(_answer, web)

    def picture(request: Request, lotId: UUID, name: str, large: bool = False) -> Response:
        def sent(headers: dict[str, str]) -> Response:
            path = results.picture(Caller(request, False), lotId, name, large=large)
            kept = headers | {"Cache-Control": "private, max-age=86400"}
            return Response(path.read_bytes(), media_type="image/webp", headers=kept)

        return answer(sent)

    def heat_map(request: Request, lotId: UUID) -> Response:
        def sent(headers: dict[str, str]) -> Response:
            path = results.file(Caller(request, False), lotId, HEAT)
            return Response(path.read_bytes(), media_type="text/html", headers=headers | ALONE)

        return answer(sent)

    def file(request: Request, lotId: UUID, name: str) -> Response:
        def sent(headers: dict[str, str]) -> Response:
            path = results.file(Caller(request, False), lotId, name)
            kind = "application/octet-stream"
            return FileResponse(path, headers=_attached(headers, path.name), media_type=kind)

        return answer(sent)

    def zip_of(request: Request, lotId: UUID, originals: bool = False) -> Response:
        def sent(headers: dict[str, str]) -> Response:
            name, items = results.every_file(Caller(request, False), lotId, originals=originals)
            told = _attached(headers, f"{name}.zip")
            return StreamingResponse(zipped(items), headers=told, media_type="application/zip")

        return answer(sent)

    _add(
        app,
        ("/lots/{lotId}/photo-image", picture, "get_lots_lotid_photo_image"),
        ("/lots/{lotId}/heat-map", heat_map, "get_lots_lotid_heat_map"),
        ("/lots/{lotId}/delivery/file", file, "get_lots_lotid_delivery_file"),
        ("/lots/{lotId}/delivery/zip", zip_of, "get_lots_lotid_delivery_zip"),
    )


def _again(app: FastAPI, results: LotResults, web: WebResponses) -> None:
    """What it takes to do the photos again (EPIC-049 Lote 2, ADR-090 D4)."""
    answer = partial(_answer, web)

    def told(request: Request, lotId: UUID) -> Response:
        def answered(headers: dict[str, str]) -> Response:
            _title, found, items = results.reproduction(Caller(request, False), lotId)
            sizes = (len(i) if isinstance(i, bytes) else i.stat().st_size for _, i in items)
            data = {"photos": len(found["photos"]), "leftOut": found["left_out"],
                    "sizeBytes": sum(sizes)}  # fmt: skip
            return JSONResponse({"data": data}, headers=headers)

        return answer(answered)

    def package(request: Request, lotId: UUID) -> Response:
        def sent(headers: dict[str, str]) -> Response:
            title, _found, items = results.reproduction(Caller(request, False), lotId)
            if not items:
                raise LotError("lot_not_found")
            named = _attached(headers, f"{title} - reprodução.zip")
            return StreamingResponse(zipped(items), headers=named, media_type="application/zip")

        return answer(sent)

    _add(
        app,
        ("/lots/{lotId}/reproduction", told, "get_lots_lotid_reproduction"),
        ("/lots/{lotId}/reproduction/zip", package, "get_lots_lotid_reproduction_zip"),
    )


def register(app: FastAPI, results: LotResults, web: WebResponses) -> None:
    _told(app, results, web)
    _sent(app, results, web)
    _again(app, results, web)
