"""HTTP translation of API-005 jobs (OpenAPI 2.7.0; EPIC-017 Lote 1).

Every job error leaves as one Problem Details code from the rest-sse contract
(REQ-RUN-006); commands require Idempotency-Key (REQ-RUN-007). The events operation
answers JSON for polling, or Server-Sent Events when the client accepts
text/event-stream (Lote 2): both read the same persisted sequence (REQ-WORKER-008).
Validation and authorization happen before the stream opens, so they still answer
Problem Details.
"""

import re
import time
from collections.abc import Callable
from typing import Annotated, Any
from uuid import UUID

from anyio import sleep
from anyio.to_thread import run_sync
from dsgeorref.contexts.identity_access.adapters.local_identity.http import (
    _credential,
    _problem,
    _provenance,
    _single_header,
)
from dsgeorref.contexts.identity_access.adapters.local_identity.web import WebResponses
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.jobs.service import job_view
from dsgeorref.contexts.job_orchestration.application.jobs.stream import stream
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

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
Limit = Annotated[int, Query(ge=1, le=500)]
After = Annotated[int, Query(ge=0)]
SEQUENCE = re.compile(r"0|[1-9][0-9]{0,9}")


class CreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planId: UUID
    executionMode: str = "worker"


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


class Caller:
    def __init__(self, request: Request, mutation: bool) -> None:
        self.secret, self.kind = _credential(request)
        guarded = mutation and self.kind == "session"
        self.request = _provenance(request, "forbidden") if guarded else None


def event_view(row: dict[str, Any]) -> dict[str, Any]:
    """OpenAPI `JobEvent`."""
    return {
        "eventId": str(row["id"]),
        "jobId": str(row["job_id"]),
        "sequence": row["sequence"],
        "type": row["type"],
        "occurredAt": row["occurred_at"].isoformat(),
        "payload": row["payload"],
    }


def accepted(row: dict[str, Any], command: str) -> dict[str, Any]:
    """OpenAPI `AcceptedOperation` for cancel and resume: the job is the operation."""
    if command == "cancel":
        state = "cancelled" if row["state"] == "cancelled" else "accepted"
        submitted = row["cancel_requested_at"]
    else:
        state, submitted = "accepted", row["updated_at"]
    return {"operationId": str(row["id"]), "state": state, "submittedAt": submitted.isoformat()}


class Routes:
    def __init__(self, runtime: Any, web: WebResponses) -> None:
        self.surface, self.web, self.profile = runtime.surface, web, runtime.profile
        self.public = dict(runtime.contract["errors"]["map"])

    def respond(self, status: int, operation: Callable[[], Any]) -> JSONResponse:
        headers = self.web.headers()
        try:
            data = operation()
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except JobError as error:
            return _problem(self.public.get(error.code, "internal_error"), headers, ERRORS)
        return JSONResponse(data, status_code=status, headers=headers)

    def create(self, request: Request, projectId: UUID, body: CreateBody) -> Any:
        def run() -> Any:
            row = self.surface.create(
                Caller(request, True), projectId, _key(request), body.planId, body.executionMode
            )
            return {"data": job_view(row)}

        return self.respond(201, run)

    def read(self, request: Request, jobId: UUID) -> Any:
        return self.respond(
            200, lambda: {"data": job_view(self.surface.get(Caller(request, False), jobId))}
        )

    def cancel(self, request: Request, jobId: UUID, body: CancelBody | None = None) -> Any:
        def run() -> Any:
            row = self.surface.cancel(Caller(request, True), jobId, _key(request))
            return {"data": accepted(row, "cancel")}

        return self.respond(202, run)

    def resume(self, request: Request, jobId: UUID) -> Any:
        def run() -> Any:
            row = self.surface.resume(Caller(request, True), jobId, _key(request))
            return {"data": accepted(row, "resume")}

        return self.respond(202, run)

    def events(
        self, request: Request, jobId: UUID, afterSequence: After = 0, limit: Limit = 100
    ) -> Any:
        if "text/event-stream" in request.headers.get("accept", ""):
            return self.stream(request, jobId, afterSequence)

        def run() -> Any:
            rows = self.surface.events(Caller(request, False), jobId, afterSequence, limit)
            page = {"limit": min(limit, 200), "nextCursor": None}
            return {"items": [event_view(row) for row in rows], "page": page}

        return self.respond(200, run)

    def stream(self, request: Request, job_id: UUID, after: int) -> Any:
        headers = self.web.headers()
        try:
            cursor = _last_event_id(request, after)
            source = self.surface.follow(Caller(request, False), job_id)
        except Denied as error:
            return _problem(error.code, headers, ERRORS)
        except JobError as error:
            return _problem(self.public.get(error.code, "internal_error"), headers, ERRORS)
        body = stream(
            source,
            cursor,
            self.profile,
            event_view,
            run=run_sync,
            sleep=sleep,
            clock=time.monotonic,
        )
        headers.update({"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
        return StreamingResponse(body, media_type="text/event-stream", headers=headers)


def _last_event_id(request: Request, after: int) -> int:
    """Last-Event-ID wins over afterSequence when the browser reconnects with it."""
    value = _single_header(request, "Last-Event-ID", "validation_failed")
    if not value:
        return after
    if SEQUENCE.fullmatch(value) is None:
        raise Denied("validation_failed")
    return int(value)


def _key(request: Request) -> str:
    return _single_header(request, "Idempotency-Key", "validation_failed")


def register(app: FastAPI, runtime: Any, web: WebResponses) -> None:
    routes = Routes(runtime, web)
    for path, method, handler, status, operation in (
        ("/projects/{projectId}/jobs", "POST", routes.create, 201, "post_projects_projectid_jobs"),
        ("/jobs/{jobId}", "GET", routes.read, 200, "get_jobs_jobid"),
        ("/jobs/{jobId}/cancel", "POST", routes.cancel, 202, "post_jobs_jobid_cancel"),
        ("/jobs/{jobId}/resume", "POST", routes.resume, 202, "post_jobs_jobid_resume"),
        ("/jobs/{jobId}/events", "GET", routes.events, 200, "get_jobs_jobid_events"),
    ):
        app.add_api_route(
            "/api/v1" + path, handler, methods=[method], status_code=status, operation_id=operation
        )
