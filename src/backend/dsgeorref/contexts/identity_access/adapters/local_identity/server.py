"""The composition of the installed server (EPIC-113 Lote 1, ADR-079).

The same services and routes of the development app, with the approved profiles of the server
and no way to create the first administrator over the network.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI
from psycopg import ProgrammingError

from .asgi import Composition, _compose, _development_routes, _project_authority_unavailable
from .settings import server_settings
from .web import WebResponses


def compose_server(*, stage_recovery: Callable[[UUID, str], None] | None = None) -> Composition:
    """The installed server's composition. Only the installer passes `stage_recovery`, and
    only with it can the first administrator be created."""
    try:
        return _compose(
            *server_settings(),
            _project_authority_unavailable,
            stage_recovery is not None,
            stage_recovery,
        )
    except (Denied, OSError, KeyError, TypeError, ValueError, OverflowError, ProgrammingError):
        raise RuntimeError("Invalid or missing server configuration") from None


def create_server_app(
    extend: Callable[[FastAPI, Any, WebResponses], None] | None = None,
) -> FastAPI:
    """The REST surface of the installed server; the first administrator already exists.

    `extend` adds the routes of the installation itself, over the same transactions."""
    composition = compose_server()
    app = _development_routes(composition, None, None)
    if extend is not None:
        extend(app, composition.tx, WebResponses(composition.policy))
    return app
