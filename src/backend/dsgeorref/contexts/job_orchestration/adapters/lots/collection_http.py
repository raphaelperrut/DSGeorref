"""HTTP translation of the history of the lots and of a lot whose folder was moved (API-005,
EPIC-037)."""

import tempfile
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.job_orchestration.application.lots.collection import AT_ONCE, LotCollection
from dsgeorref.contexts.job_orchestration.application.lots.moving import LotMoves
from dsgeorref.contexts.job_orchestration.application.lots.ports import Record
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict

from .http import Caller
from .results_http import _answer, _attached
from .table import table, told

CHUNK = 1 << 20
GEOPACKAGE = "application/geopackage+sqlite3"
Draw = Callable[[Path, list[Record]], None]


class FolderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folderPath: Any = None
    folderEntryId: Any = None


def past_view(row: Record) -> dict[str, Any]:
    lot, found, project = row["lot"], row["found"], row["project"]
    return {
        "lotId": str(lot["id"]),
        "lotName": lot["name"],
        "projectId": str(lot["project_id"]),
        "projectName": project.name,
        "opens": project.opens,
        "changes": project.changes,
        "matchedPhotos": lot["matched"],
        "finishedAt": lot["finished_at"].isoformat(),
        "path": row["path"],
        "format": row["format"],
        "folderMissing": row["missing"],
        "found": found
        and {
            "georeferenced": found["georeferenced"],
            "others": found["others"],
            "sheets": found["sheets"],
            "sheetNames": found["inom"],
            "outline": found["outline"],
        },
    }


def drawn(row: Record) -> Record:
    """A lot and its photos for the map file: only the ones that have a place."""
    lot, found = row["lot"], row["found"] or {"outline": [], "sheets": [], "inom": []}
    same = {"projeto": row["project"].name, "lote": lot["name"]}
    photos = [{"outline": p["shape"]["outline"], **same, **told(p)}
              for p in row["photos"] if p["shape"]]  # fmt: skip
    return {
        "outline": found["outline"],
        "photos": photos,
        **same,
        "terminado_em": lot["finished_at"].astimezone().strftime("%Y-%m-%d"),
        "georreferenciadas": found.get("georeferenced"),
        "sem_georreferencia": found.get("others"),
        "folhas_mi": ", ".join(found["sheets"]),
        "folhas_inom": ", ".join(found["inom"]),
        "pasta": row["path"],
        "pasta_no_lugar": "não" if row["missing"] else "sim",
    }


def _geopackage(lots: Iterable[Record], draw: Draw) -> Iterator[bytes]:
    """A database is not written in order: it is made whole, apart, and leaves with the answer."""
    with tempfile.TemporaryDirectory(prefix="dsgeorref-lista-") as folder:
        path = Path(folder) / "lista.gpkg"
        draw(path, [drawn(row) for row in lots])
        with path.open("rb") as file:
            while block := file.read(CHUNK):
                yield block


def register(
    app: FastAPI, lots: LotCollection, moves: LotMoves, draw: Draw, web: WebResponses
) -> None:
    def history(
        request: Request, search: str | None = None, cursor: str | None = None, limit: int = AT_ONCE
    ) -> Response:
        def answered(headers: dict[str, str]) -> Response:
            found = lots.page(Caller(request, False), search, cursor, limit)
            told = {
                "lots": [past_view(r) for r in found["lots"]],
                "total": found["total"],
                "nextCursor": found["next"],
            }
            return JSONResponse({"data": told}, headers=headers)

        return _answer(web, answered)

    def listed(
        request: Request, search: str | None = None, format: Literal["csv", "gpkg"] = "csv"
    ) -> Response:
        def sent(headers: dict[str, str]) -> Response:
            found = lots.listed(Caller(request, False), search)
            told = _attached(headers, f"lotes {datetime.now():%Y-%m-%d}.{format}")
            made = table(found) if format == "csv" else _geopackage(found, draw)
            kind = "text/csv; charset=utf-8" if format == "csv" else GEOPACKAGE
            return StreamingResponse(made, headers=told, media_type=kind)

        return _answer(web, sent)

    def moved(
        request: Request,
        lotId: UUID,
        body: FolderBody,
        key: Annotated[str, Header(alias="Idempotency-Key")],
    ) -> Response:
        def answered(headers: dict[str, str]) -> Response:
            given = {"address": body.folderPath, "folder_entry": body.folderEntryId}
            output = moves.move(Caller(request, True), lotId, key, given)
            return JSONResponse({"data": {"path": str(output / "entrega")}}, headers=headers)

        return _answer(web, answered)

    path = "/api/v1/lot-history"
    app.add_api_route(path, history, methods=["GET"], operation_id="get_lot_history")
    app.add_api_route(path + "/list", listed, methods=["GET"], operation_id="get_lot_history_list")
    app.add_api_route(
        "/api/v1/lots/{lotId}/folder",
        moved,
        methods=["POST"],
        operation_id="post_lots_lotid_folder",
    )
