"""Runs the installed server: the REST surface at its HTTPS address (EPIC-113 Lote 1).

The surface is the one the development app already has, composed by BC-002 in `server` mode.
Someone who opens the address by another name is taken to the right one, because the login
accepts requests of one origin only. The screens come with EPIC-031; until then `/` says
that the server is on.
"""

import os
from collections.abc import Awaitable, Callable
from html import escape
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from dsgeorref.contexts.release_installation.domain.server.config import ServerConfig

from . import files
from .database import dsn

ROOT = Path(__file__).resolve().parents[7]
SECURITY = ROOT / "infra/server/seguranca-0.1.0.json"
THROTTLE = ROOT / "infra/server/tentativas-de-login-0.1.0.json"
POLICY = ROOT / "contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json"
IDENTITY = "dsgeorref.contexts.identity_access.adapters.local_identity.server"
ON = {
    "pt-BR": ("O servidor está ligado.", "As telas chegam na próxima versão."),
    "en": ("The server is on.", "The screens come with the next version."),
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
    stage_recovery: Callable[[UUID, str], None],
) -> Any:
    os.environ.update(environment(folder, config, secrets))
    return import_module(IDENTITY).compose_server(stage_recovery=stage_recovery)


class Front:
    """The one address: `/api` to the REST surface, the rest to the page."""

    def __init__(self, api: Any, config: ServerConfig) -> None:
        self.api, self.origin = api, config.origin
        self.host = urlsplit(config.origin).netloc.encode()
        title, text = ON[config.language]
        self.page = (
            f'<!doctype html><html lang="{config.language}"><meta charset="utf-8">'
            f"<title>DSGeorref</title><h1>DSGeorref</h1><p>{escape(title)} {escape(text)}</p>"
        ).encode()

    async def __call__(self, scope: Message, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith("/api/"):
            await self.api(scope, receive, send)
            return
        host = next((v for k, v in scope["headers"] if k == b"host"), b"").lower()
        if scope["method"] not in ("GET", "HEAD"):
            await self._answer(send, 405, [(b"allow", b"GET, HEAD")])
        elif host != self.host:  # never to where the request says: always to the configured one
            await self._answer(send, 307, [(b"location", f"{self.origin}/".encode())])
        elif scope["path"] != "/":
            await self._answer(send, 404, [])
        else:
            page = self.page if scope["method"] == "GET" else b""
            await self._answer(send, 200, [(b"content-type", b"text/html; charset=utf-8")], page)

    async def _answer(
        self, send: Send, status: int, headers: list[tuple[bytes, bytes]], body: bytes = b""
    ) -> None:
        safe = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"content-security-policy", b"default-src 'self'; frame-ancestors 'none'"),
            (b"referrer-policy", b"no-referrer"),
            (b"cache-control", b"no-store"),
            *headers,
        ]
        await send({"type": "http.response.start", "status": status, "headers": safe})
        await send({"type": "http.response.body", "body": body})


def app(folder: Path, config: ServerConfig, secrets: dict[str, str]) -> Front:
    os.environ.update(environment(folder, config, secrets))
    return Front(import_module(IDENTITY).create_server_app(), config)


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
