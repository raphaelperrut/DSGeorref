"""The satellite scenes the lots downloaded, kept for the next ones, as the administrator sees them
(EPIC-061 Lote 2, ADR-093 D5): GET /admin/scenes and DELETE /admin/scenes/{sceneId}.

The store itself is the reference side's (`scene_search/stock.py`); here the lots of the system
get their names, and one that is running keeps what it uses.
"""

import re
from collections.abc import Mapping
from datetime import datetime
from importlib import import_module
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from .http import IDENTITY, ServerDesk

STOCK = "dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.stock"
LOTS = "dsgeorref.contexts.job_orchestration"
DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})([01]\d)([0-3]\d)(?!\d)")


def store_of(output: str) -> Path:
    return Path(output) / str(import_module(f"{LOTS}.adapters.lots.process").SCENES)


def idle_bytes(output: str) -> int:
    """What leaves by itself when a lot does not fit."""
    folder = store_of(output)
    return sum(s.size for s in import_module(STOCK).Stock(folder).idle()) if folder.is_dir() else 0


def acquired(scene_id: str) -> str | None:
    """The first date in the name of a scene, as the INPE and the USGS write it."""
    for found in DATE.finditer(scene_id):
        try:
            return datetime.strptime("".join(found.groups()), "%Y%m%d").date().isoformat()
        except ValueError:
            continue
    return None


class SceneDesk:
    def __init__(self, desk: ServerDesk, uow: Any, names: Any) -> None:
        """`names`: of the projects, by their ids."""
        self.desk, self.uow, self.names = desk, uow, names
        self._one = Lock()

    def _lots(self) -> dict[str, Any]:
        """Every lot there is, by the name the scripts know it by."""
        with self.uow() as store:
            return {f"lote-{lot['id'].hex[-12:]}": lot for lot in store.existing()}

    def _stock(self, lots: Mapping[str, Any]) -> Any:
        places = {name: Path(lot["output_path"]) for name, lot in lots.items()}
        return import_module(STOCK).Stock(store_of(self.desk.config.paths["output"]), places)

    def view(self, caller: Any) -> dict[str, Any]:
        with self.desk.tx.access.uow() as store:
            self.desk.enter(store, caller, "server:read")
        lots = self._lots()
        found = self._stock(lots).scenes()
        used = {name for s in found for name in s.lots.values() if name in lots}
        projects = self.names(list({lots[name]["project_id"] for name in used}))
        return {"sizeBytes": sum(s.size for s in found),
                "scenes": [_told(s, lots, projects) for s in found]}  # fmt: skip

    def delete(self, caller: Any, scene_id: str) -> dict[str, Any]:
        denied: Any = import_module(f"{IDENTITY}.domain.local_identity.models").Denied
        refused: Any = import_module(f"{LOTS}.domain.lots.model")
        with self._one, self.desk.tx.access.uow() as store:
            actor = self.desk.enter(store, caller, "server:update")
            lots = self._lots()
            stock = self._stock(lots)
            scene = next((s for s in stock.scenes() if s.scene_id == scene_id), None)
            if scene is None:
                raise denied("not_found")
            users = [lots[name] for name in scene.lots.values() if name in lots]
            if any(lot["state"] in refused.WAITING for lot in users):
                raise refused.LotError("lots_in_progress")
            freed, left = stock.drop(scene)
            self.desk.tx.observe(store, actor, "StoredSceneDeleted", actor)
        return {"freedBytes": freed, "filesLeft": left}


def _told(
    scene: Any, lots: Mapping[str, Any], projects: Mapping[UUID, str]
) -> dict[str, Any]:  # fmt: skip
    rows: list[dict[str, Any]] = []
    for folder, name in scene.lots.items():
        lot = lots.get(name or "")
        rows.append({
            "lotId": str(lot["id"]) if lot else None,
            "name": lot["name"] if lot else folder,
            "projectName": projects.get(lot["project_id"]) if lot else None,
        })  # fmt: skip
    return {
        "sceneId": scene.scene_id,
        "sourceId": scene.source_id,
        "acquiredOn": acquired(scene.scene_id),
        "sizeBytes": scene.size,
        "attribution": scene.attribution,
        "lastUsedAt": scene.used_at,
        "lots": sorted(rows, key=_order),
    }


def _order(row: Mapping[str, Any]) -> tuple[str, str]:
    return str(row["projectName"] or "~"), str(row["name"])


def register(app: FastAPI, scenes: SceneDesk, web: Any) -> None:
    people: Any = import_module(f"{IDENTITY}.adapters.local_identity.people_http")
    problem: Any = import_module(f"{IDENTITY}.adapters.local_identity.http")._problem
    denied: Any = import_module(f"{IDENTITY}.domain.local_identity.models").Denied
    busy: Any = import_module(f"{LOTS}.domain.lots.model").LotError
    caller: Any = import_module(f"{LOTS}.adapters.lots.http").Caller

    def answer(operation: Any) -> Response:
        headers = web.headers()
        try:
            return JSONResponse({"data": operation()}, headers=headers)
        except denied as error:
            refused: Response = problem(error.code, headers, people.ERRORS)
        except busy as error:
            refused = problem(error.public, headers, people.ERRORS, detail=error.code)
        return refused

    def view(request: Request) -> Response:
        return answer(lambda: scenes.view(caller(request, False)))

    def delete(request: Request, sceneId: str) -> Response:
        return answer(lambda: scenes.delete(caller(request, True), sceneId))

    app.add_api_route(
        "/api/v1/admin/scenes", view, methods=["GET"], operation_id="get_admin_scenes"
    )
    app.add_api_route(
        "/api/v1/admin/scenes/{sceneId}",
        delete,
        methods=["DELETE"],
        operation_id="delete_admin_scenes_sceneid",
    )
