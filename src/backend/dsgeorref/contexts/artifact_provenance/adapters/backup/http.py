"""HTTP translation of POST /admin/backups and POST /admin/restores/validate (API-010)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from dsgeorref.contexts.artifact_provenance.domain.backup.model import BackupError
from dsgeorref.contexts.identity_access.adapters.local_identity.http import (
    _credential,
    _problem,
    _provenance,
    _single_header,
)
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

ERRORS = {
    "validation_failed": 422,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "precondition_failed": 412,
    "rate_limited": 429,
    "internal_error": 500,
}


@dataclass(frozen=True)
class Caller:
    secret: str
    kind: str
    request: Any


class BackupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    classes: Any = None
    label: Any = None


class ValidateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    backupSetId: UUID
    targetProfile: Any = None


def _caller(request: Request) -> Caller:
    secret, kind = _credential(request)
    return Caller(secret, kind, _provenance(request, "forbidden") if kind == "session" else None)


def backup_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "backupSetId": str(row["id"]),
        "state": row["state"],
        "createdAt": row["created_at"].isoformat(),
        "manifestSha256": row.get("manifest_sha256"),
    }


def validation_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "validationId": str(row["id"]),
        "backupSetId": str(row["backup_set_id"]),
        "state": row["state"],
        "findings": list(row["findings"]),
    }


def register(app: FastAPI, runtime: Any, web: WebResponses) -> None:
    service = runtime.service

    def respond(operation: Callable[[], Any]) -> JSONResponse:
        headers = web.headers()
        try:
            data = operation()
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except BackupError as error:
            return _problem(error.public, headers, ERRORS)
        return JSONResponse({"data": data}, status_code=202, headers=headers)

    def create(request: Request, body: BackupBody) -> JSONResponse:
        key = _single_header(request, "Idempotency-Key", "validation_failed")
        return respond(
            lambda: backup_view(service.create(_caller(request), key, body.classes, body.label))
        )

    def validate(request: Request, body: ValidateBody) -> JSONResponse:
        key = _single_header(request, "Idempotency-Key", "validation_failed")
        return respond(
            lambda: validation_view(
                service.check(_caller(request), key, body.backupSetId, body.targetProfile)
            )
        )

    app.add_api_route(
        "/api/v1/admin/backups",
        create,
        methods=["POST"],
        status_code=202,
        operation_id="post_admin_backups",
    )
    app.add_api_route(
        "/api/v1/admin/restores/validate",
        validate,
        methods=["POST"],
        status_code=202,
        operation_id="post_admin_restores_validate",
    )
