"""HTTP translation of API-005 jobs (OpenAPI 2.9.0; EPIC-017, EPIC-018/019 Lote 3).

GET /admin/governor (API-010, EPIC-019) shows the Resource Governor to administrators.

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
from typing import Annotated, Any, Literal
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
from dsgeorref.contexts.job_orchestration.application.jobs.stream import stream
from dsgeorref.contexts.job_orchestration.application.jobs.views import (
    accepted,
    attempt_view,
    event_view,
    item_view,
    job_view,
    quota_view,
)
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
ItemLimit = Annotated[int, Query(ge=1, le=200)]
After = Annotated[int, Query(ge=0)]
SEQUENCE = re.compile(r"0|[1-9][0-9]{0,9}")


class CreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planId: UUID
    executionMode: str = "worker"


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


class PriorityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    priority: Literal["low", "normal", "high"]


class QuotaBody(BaseModel):
    """A project's quota (EPIC-068): an absent or null limit is the global policy."""

    model_config = ConfigDict(extra="forbid")
    share: float | None = Field(default=None, gt=0, le=1, strict=True)
    maxStages: int | None = Field(default=None, ge=1, le=1024, strict=True)


class Caller:
    def __init__(self, request: Request, mutation: bool) -> None:
        self.secret, self.kind = _credential(request)
        guarded = mutation and self.kind == "session"
        self.request = _provenance(request, "forbidden") if guarded else None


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

    def pause(self, request: Request, jobId: UUID) -> Any:
        def run() -> Any:
            row = self.surface.pause(Caller(request, True), jobId, _key(request))
            return {"data": accepted(row, "pause")}

        return self.respond(202, run)

    def items(
        self, request: Request, jobId: UUID, cursor: str | None = None, limit: ItemLimit = 100
    ) -> Any:
        def run() -> Any:
            if cursor is not None and SEQUENCE.fullmatch(cursor) is None:
                raise Denied("validation_failed")
            start = int(cursor) if cursor is not None else 0
            rows, following = self.surface.items(Caller(request, False), jobId, start, limit)
            page = {"limit": limit, "nextCursor": None if following is None else str(following)}
            return {"items": [item_view(row) for row in rows], "page": page}

        return self.respond(200, run)

    def cancel_item(self, request: Request, jobId: UUID, itemId: UUID) -> Any:
        def run() -> Any:
            row = self.surface.cancel_item(Caller(request, True), jobId, itemId, _key(request))
            return {"data": accepted(row, "cancel_item")}

        return self.respond(202, run)

    def priority(self, request: Request, jobId: UUID, body: PriorityBody) -> Any:
        def run() -> Any:
            caller = Caller(request, True)
            row = self.surface.set_priority(caller, jobId, body.priority, _key(request))
            return {"data": accepted(row, "priority")}

        return self.respond(202, run)

    def pause_item(self, request: Request, jobId: UUID, itemId: UUID) -> Any:
        def run() -> Any:
            row = self.surface.pause_item(Caller(request, True), jobId, itemId, _key(request))
            return {"data": accepted(row, "pause_item")}

        return self.respond(202, run)

    def resume_item(self, request: Request, jobId: UUID, itemId: UUID) -> Any:
        def run() -> Any:
            row = self.surface.resume_item(Caller(request, True), jobId, itemId, _key(request))
            return {"data": accepted(row, "resume_item")}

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


class JobObservationRoutes(Routes):
    """EPIC-069: what a job's readers see of it beyond its state: its timeline, its progress
    with the ETA, and its diagnosis."""

    def attempts(
        self, request: Request, jobId: UUID, cursor: str | None = None, limit: ItemLimit = 100
    ) -> Any:
        """EPIC-069: the job's attempts by start time, its timeline."""

        def run() -> Any:
            if cursor is not None and SEQUENCE.fullmatch(cursor) is None:
                raise Denied("validation_failed")
            start = int(cursor) if cursor is not None else 0
            rows, following = self.surface.attempts(Caller(request, False), jobId, start, limit)
            page = {"limit": limit, "nextCursor": None if following is None else str(following)}
            return {"items": [attempt_view(row) for row in rows], "page": page}

        return self.respond(200, run)

    def progress(self, request: Request, jobId: UUID) -> Any:
        """EPIC-069: progress per stage and the ETA as a range with a confidence."""
        return self.respond(
            200, lambda: {"data": self.surface.progress(Caller(request, False), jobId)}
        )

    def diagnosis(self, request: Request, jobId: UUID) -> Any:
        """EPIC-069: why the job waits and the safe actions the caller may run on it."""
        return self.respond(
            200, lambda: {"data": self.surface.diagnose(Caller(request, False), jobId)}
        )


class AdminRoutes(JobObservationRoutes):
    """The instance administration of BC-010: the Resource Governor, project quotas, the
    scheduler metrics and SLOs, and the scheduler bundles (AdminSurface)."""

    def __init__(self, runtime: Any, web: WebResponses) -> None:
        super().__init__(runtime, web)
        self.admin = runtime.admin

    def governor(self, request: Request) -> Any:
        return self.respond(200, lambda: {"data": self.admin.governor(Caller(request, False))})

    def metrics(self, request: Request) -> Any:
        return self.respond(200, lambda: {"data": self.admin.metrics(Caller(request, False))})

    def slos(self, request: Request) -> Any:
        return self.respond(200, lambda: {"data": self.admin.slos(Caller(request, False))})

    def scheduler_bundle(self, request: Request, jobId: UUID) -> Any:
        """EPIC-104: the job's scheduler decisions, redacted and signed (ADR-061)."""
        return self.respond(
            200, lambda: {"data": self.admin.scheduler_bundle(Caller(request, False), jobId)}
        )

    def quota(self, request: Request, projectId: UUID) -> Any:
        def run() -> Any:
            return {"data": quota_view(self.admin.quota(Caller(request, False), projectId))}

        return self.respond(200, run)

    def set_quota(self, request: Request, projectId: UUID, body: QuotaBody) -> Any:
        def run() -> Any:
            caller, key = Caller(request, True), _key(request)
            row = self.admin.set_quota(caller, projectId, body.share, body.maxStages, key)
            return {"data": quota_view(row)}

        return self.respond(200, run)


def _key(request: Request) -> str:
    return _single_header(request, "Idempotency-Key", "validation_failed")


def register(app: FastAPI, runtime: Any, web: WebResponses) -> None:
    routes, bundle = AdminRoutes(runtime, web), "/admin/jobs/{jobId}/scheduler-bundle"
    for path, method, handler, status, operation in (
        ("/projects/{projectId}/jobs", "POST", routes.create, 201, "post_projects_projectid_jobs"),
        ("/jobs/{jobId}", "GET", routes.read, 200, "get_jobs_jobid"),
        ("/jobs/{jobId}/cancel", "POST", routes.cancel, 202, "post_jobs_jobid_cancel"),
        ("/jobs/{jobId}/resume", "POST", routes.resume, 202, "post_jobs_jobid_resume"),
        ("/jobs/{jobId}/events", "GET", routes.events, 200, "get_jobs_jobid_events"),
        ("/jobs/{jobId}/pause", "POST", routes.pause, 202, "post_jobs_jobid_pause"),
        ("/jobs/{jobId}/priority", "POST", routes.priority, 202, "post_jobs_jobid_priority"),
        ("/jobs/{jobId}/items", "GET", routes.items, 200, "get_jobs_jobid_items"),
        (
            "/jobs/{jobId}/items/{itemId}/cancel",
            "POST",
            routes.cancel_item,
            202,
            "post_jobs_jobid_items_itemid_cancel",
        ),
        (
            "/jobs/{jobId}/items/{itemId}/pause",
            "POST",
            routes.pause_item,
            202,
            "post_jobs_jobid_items_itemid_pause",
        ),
        (
            "/jobs/{jobId}/items/{itemId}/resume",
            "POST",
            routes.resume_item,
            202,
            "post_jobs_jobid_items_itemid_resume",
        ),
        ("/admin/governor", "GET", routes.governor, 200, "get_admin_governor"),
        ("/admin/scheduler/metrics", "GET", routes.metrics, 200, "get_admin_scheduler_metrics"),
        ("/admin/scheduler/slos", "GET", routes.slos, 200, "get_admin_scheduler_slos"),
        (bundle, "GET", routes.scheduler_bundle, 200, "get_admin_jobs_jobid_scheduler_bundle"),
        ("/jobs/{jobId}/attempts", "GET", routes.attempts, 200, "get_jobs_jobid_attempts"),
        ("/jobs/{jobId}/progress", "GET", routes.progress, 200, "get_jobs_jobid_progress"),
        ("/jobs/{jobId}/diagnosis", "GET", routes.diagnosis, 200, "get_jobs_jobid_diagnosis"),
        (
            "/admin/projects/{projectId}/quota",
            "GET",
            routes.quota,
            200,
            "get_admin_projects_projectid_quota",
        ),
        (
            "/admin/projects/{projectId}/quota",
            "PUT",
            routes.set_quota,
            200,
            "put_admin_projects_projectid_quota",
        ),
    ):
        app.add_api_route(
            "/api/v1" + path, handler, methods=[method], status_code=status, operation_id=operation
        )
