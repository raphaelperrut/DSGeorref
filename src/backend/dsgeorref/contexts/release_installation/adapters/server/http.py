"""The server as its administrator sees it: address, folders and graphics card (EPIC-031).

GET and PUT /admin/server (OpenAPI 2.21.0). Changing a folder writes `servidor.json`; what a
lot already delivered stays where it is, and the next one uses the new folder.
"""

import shutil
import subprocess
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from threading import Lock
from typing import Any

from dsgeorref.contexts.release_installation.domain.server.config import (
    MADE,
    PATHS,
    ServerConfig,
    SetupError,
    parse,
)
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from . import files, installing

IDENTITY = "dsgeorref.contexts.identity_access"
GPU = ("nvidia-smi", "--query-gpu=name", "--format=csv,noheader")


class FoldersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    output: str
    analysis: str
    mosaic: str
    terrain: str
    sparse_model: str
    semidense_model: str


def graphics_card() -> str | None:
    """The card the lots can use, or None: without one they run on the processor."""
    command = shutil.which(GPU[0])
    if command is None:
        return None
    try:
        done = subprocess.run(  # nosec B603
            [command, *GPU[1:]], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    names = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    return names[0][:128] if done.returncode == 0 and names else None


def _folder(name: str, path: Path) -> dict[str, Any]:
    found = installing.there(name, path)
    free = shutil.disk_usage(path).free if found and name in MADE else None
    return {"name": name, "path": str(path), "found": found, "freeBytes": free}


class ServerDesk:
    """The one configuration of the running server; the file on disk always says the same."""

    def __init__(self, folder: Path, config: ServerConfig, tx: Any) -> None:
        self.folder, self.config, self.tx = folder, config, tx
        self._lock = Lock()
        self.moved: Callable[[], None] = lambda: None  # what to do when the folders change
        self.closing: Callable[[], None] = lambda: None  # and when the server is turned off

    def _enter(self, store: Any, caller: Any, action: str) -> Any:
        denied: Any = import_module(f"{IDENTITY}.domain.local_identity.models").Denied
        if caller.kind != "session":
            raise denied("forbidden")
        principal = self.tx.access.load(store, caller.secret, caller.kind)
        if caller.request is not None:
            self.tx.browser_guard(principal, caller.request)
        self.tx.access.enforce(store, principal, action)
        self.tx.eligible(store, action, principal.account.id)
        return principal.account.id

    def view(self, caller: Any) -> dict[str, Any]:
        with self.tx.access.uow() as store:
            self._enter(store, caller, "server:read")
        return self._status()

    def _status(self) -> dict[str, Any]:
        return {
            "address": self.config.origin,
            "language": self.config.language,
            "folders": [_folder(name, Path(self.config.paths[name])) for name in PATHS],
            "gpu": graphics_card(),
        }

    def change(self, caller: Any, paths: dict[str, str]) -> dict[str, Any]:
        paths = {name: path.strip().strip('"') for name, path in paths.items()}
        with self._lock, self.tx.access.uow() as store:
            actor = self._enter(store, caller, "server:update")
            if self.tx.request(store, "put_admin_server", actor, caller.key, paths) is None:
                config = parse({**self.config.document(), "paths": paths})
                installing.check_paths(None, config)
                self.tx.finish(store, "put_admin_server", actor, caller.key, actor)
                self.tx.observe(store, actor, "ServerFoldersChanged", actor)
                files.write_config(self.folder, config)
                self.config = config
                self.moved()
        return self._status()


def register(app: FastAPI, desk: ServerDesk, web: Any) -> None:
    people: Any = import_module(f"{IDENTITY}.adapters.local_identity.people_http")
    problem: Any = import_module(f"{IDENTITY}.adapters.local_identity.http")._problem
    denied: Any = import_module(f"{IDENTITY}.domain.local_identity.models").Denied
    errors = {**people.ERRORS, "folder_unavailable": 422}

    def answer(operation: Any) -> Response:
        headers = web.headers()
        try:
            return JSONResponse({"data": operation()}, headers=headers)
        except denied as error:
            refused: Response = problem(error.code, headers, errors)
        except SetupError as error:
            refused = problem("folder_unavailable", headers, errors, detail=folder_problem(error))
        return refused

    def view(request: Request) -> Response:
        return answer(lambda: desk.view(people.reading(request)))

    def change(request: Request, body: FoldersBody) -> Response:
        return answer(lambda: desk.change(people.changing(request), body.model_dump()))

    for method, handler in (("GET", view), ("PUT", change)):
        app.add_api_route(
            "/api/v1/admin/server",
            handler,
            methods=[method],
            operation_id=f"{method.lower()}_admin_server",
        )


def folder_problem(error: SetupError) -> str:
    """`name:reason`, for the screen to say it beside the right field in its language."""
    return f"{error.values.get('name', '')}:{error.code}"
