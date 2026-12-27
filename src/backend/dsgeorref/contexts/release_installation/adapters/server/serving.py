"""Runs the installed server: the REST surface at its HTTPS address (EPIC-113 Lote 1).

The surface is the one the development app already has, composed by BC-002 in `server` mode.
Someone who opens the address by another name is taken to the right one, because the login
accepts requests of one origin only. The screens are the ones built in `src/frontend/dist`
(EPIC-031), so the server needs no Node.
"""

import hashlib
import os
from collections.abc import Awaitable, Callable
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from dsgeorref.contexts.release_installation.domain.server.config import ServerConfig, SetupError

from . import files
from .database import dsn

ROOT = Path(__file__).resolve().parents[7]
SECURITY = ROOT / "infra/server/seguranca-0.1.0.json"
THROTTLE = ROOT / "infra/server/tentativas-de-login-0.1.0.json"
POLICY = ROOT / "contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json"
IDENTITY = "dsgeorref.contexts.identity_access.adapters.local_identity.server"
DESK = "dsgeorref.contexts.release_installation.adapters.server.http"
SCREENS = ROOT / "src/frontend/dist"
# The crest of who installs it, from the folder of the installation: it is not of the project.
CREST = "brasao.png"
KINDS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


def environment(folder: Path, config: ServerConfig, secrets: dict[str, str]) -> dict[str, str]:
    return {
        "DSGEOREF_LANGUAGE": config.language,
        "DSGEOREF_IDENTITY_MODE": "server",
        "DSGEOREF_IDENTITY_ORIGIN": config.origin,
        "DSGEOREF_IDENTITY_DSN": dsn(config.database, secrets["database_password"]),
        "DSGEOREF_IDENTITY_POLICY": str(POLICY),
        "DSGEOREF_IDENTITY_SECURITY_PROFILE": str(SECURITY),
        "DSGEOREF_IDENTITY_THROTTLE_PROFILE": str(THROTTLE),
        "DSGEOREF_IDENTITY_REPLAY_KEY_HEX": secrets["replay_key"],
        "DSGEOREF_IDENTITY_THROTTLE_KEY_HEX": secrets["throttle_key"],
        "DSGEOREF_WORKSPACE_OBJECTS_DIR": str(folder / "objetos"),
    }


def composition(
    folder: Path,
    config: ServerConfig,
    secrets: dict[str, str],
    stage_recovery: Callable[[UUID, str], None] | None,
) -> Any:
    os.environ.update(environment(folder, config, secrets))
    return import_module(IDENTITY).compose_server(stage_recovery=stage_recovery)


class Screens:
    """The built screens, read once: the page in the language chosen, and what it loads."""

    def __init__(self, folder: Path, language: str, crest: Path | None = None) -> None:
        self.files: dict[str, tuple[bytes, str, str]] = {}
        shown = crest is not None and crest.is_file()
        opening = f'<html lang="{language}"{" data-crest" if shown else ""}>'.encode()
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix in KINDS:
                content = path.read_bytes()
                if path.name == "index.html":
                    content = content.replace(b'<html lang="pt-BR">', opening)
                self._add(f"/{path.relative_to(folder).as_posix()}", content)
        if "/index.html" not in self.files:
            raise SetupError("screens", path=folder)
        if crest is not None and shown:
            self._add(f"/{CREST}", crest.read_bytes())

    def _add(self, address: str, content: bytes) -> None:
        tag = f'"{hashlib.sha256(content).hexdigest()[:32]}"'
        self.files[address] = (content, KINDS[Path(address).suffix], tag)

    def find(self, path: str) -> tuple[bytes, str, str] | None:
        """A name with an extension is a file; any other address is a screen."""
        last = path.rpartition("/")[2]
        return self.files.get(path) if "." in last else self.files["/index.html"]


class Front:
    """The one address: `/api` to the REST surface, the rest to the screens."""

    def __init__(self, api: Any, config: ServerConfig, crest: Path | None = None) -> None:
        self.api, self.origin = api, config.origin
        self.host = urlsplit(config.origin).netloc.encode()
        self.screens = Screens(SCREENS, config.language, crest)

    async def __call__(self, scope: Message, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith("/api/"):
            await self.api(scope, receive, send)
            return
        given = dict(reversed(scope["headers"]))
        found = self.screens.find(scope["path"])
        if scope["method"] not in ("GET", "HEAD"):
            await self._answer(send, 405, [(b"allow", b"GET, HEAD")])
        elif given.get(b"host", b"").lower() != self.host:
            # never to where the request says: always to the configured address
            await self._answer(send, 307, [(b"location", f"{self.origin}/".encode())])
        elif found is None:
            await self._answer(send, 404, [])
        else:
            content, kind, tag = found
            headers = [(b"content-type", kind.encode()), (b"etag", tag.encode())]
            if given.get(b"if-none-match") == tag.encode():
                await self._answer(send, 304, headers[1:])
            else:
                await self._answer(send, 200, headers, content if scope["method"] == "GET" else b"")

    async def _answer(
        self, send: Send, status: int, headers: list[tuple[bytes, bytes]], body: bytes = b""
    ) -> None:
        safe = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"content-security-policy", b"default-src 'self'; frame-ancestors 'none'"),
            (b"referrer-policy", b"no-referrer"),
            (b"cache-control", b"no-cache"),
            *headers,
        ]
        await send({"type": "http.response.start", "status": status, "headers": safe})
        await send({"type": "http.response.body", "body": body})


def app(folder: Path, config: ServerConfig, secrets: dict[str, str]) -> Front:
    os.environ.update(environment(folder, config, secrets))

    def desk(api: Any, tx: Any, web: Any) -> None:
        http = import_module(DESK)
        http.register(api, http.ServerDesk(folder, config, tx), web)

    return Front(import_module(IDENTITY).create_server_app(desk), config, folder / CREST)


def serve(folder: Path, config: ServerConfig, secrets: dict[str, str]) -> None:
    """Until it is stopped. Every network card: the other computers open it too (D1)."""
    uvicorn = import_module("uvicorn")
    uvicorn.run(
        app(folder, config, secrets),
        host="0.0.0.0",  # nosec B104
        port=config.port,
        ssl_keyfile=str(folder / files.KEY),
        ssl_certfile=str(folder / files.CERTIFICATE),
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_level="warning",
    )
