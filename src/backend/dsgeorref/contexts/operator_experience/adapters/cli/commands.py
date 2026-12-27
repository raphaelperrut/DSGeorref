"""The read commands of EPIC-020 Lote 1: each one runs the operation its REST route runs.

Every handler calls the same application service or surface as the REST adapter and
returns the body of the REST success response (its OpenAPI schema), so `--json` is the
API contract. `TEXT` says how people see it: the fields of one resource, or the columns
of a list.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from dsgeorref.contexts.job_orchestration.application.jobs.views import (
    attempt_view,
    event_view,
    item_view,
    job_view,
    quota_view,
)
from dsgeorref.contexts.project_workspace.application.catalog.assets import asset_view
from dsgeorref.contexts.project_workspace.application.catalog.projects import view
from dsgeorref.contexts.project_workspace.application.catalog.views import (
    decode_cursor,
    entry_view,
    next_cursor,
    root_view,
)

from .exports import admin_bundle
from .session import JOBS, WORKSPACE, Session

Document = dict[str, Any]
Handler = Callable[[Session, Any], Document]
# GET /admin/resources reuses a snapshot this recent instead of probing again.
RESOURCES_MAX_AGE = 60


def projects_list(session: Session, args: Any) -> Document:
    projects = session.context(WORKSPACE).projects
    rows = projects.list(session.credential, decode_cursor(args.cursor), args.limit)
    page = {"limit": args.limit, "nextCursor": next_cursor(rows, args.limit)}
    return {"items": [view(row) for row in rows], "page": page}


def projects_show(session: Session, args: Any) -> Document:
    projects = session.context(WORKSPACE).projects
    return {"data": view(projects.get(session.credential, args.project_id))}


def workspace_roots(session: Session, _args: Any) -> Document:
    rows = session.context(WORKSPACE).workspace.roots(session.credential)
    items = [root_view(row) for row in rows]
    return {"items": items, "page": {"limit": max(1, len(items)), "nextCursor": None}}


def workspace_ls(session: Session, args: Any) -> Document:
    workspace = session.context(WORKSPACE).workspace
    entries, following = workspace.entries(
        session.credential, args.root_id, args.parent, args.cursor, args.limit, args.kind
    )
    items = [entry_view(entry, args.root_id) for entry in entries]
    return {"items": items, "page": {"limit": args.limit, "nextCursor": following}}


def assets_show(session: Session, args: Any) -> Document:
    workspace = session.context(WORKSPACE).workspace
    return {"data": asset_view(workspace.asset(session.credential, args.asset_id))}


def jobs_show(session: Session, args: Any) -> Document:
    surface = session.context(JOBS).surface
    return {"data": job_view(surface.get(session.credential, args.job_id))}


def jobs_items(session: Session, args: Any) -> Document:
    surface = session.context(JOBS).surface
    rows, following = surface.items(session.credential, args.job_id, args.cursor, args.limit)
    page = {"limit": args.limit, "nextCursor": None if following is None else str(following)}
    return {"items": [item_view(row) for row in rows], "page": page}


def jobs_events(session: Session, args: Any) -> Document:
    surface = session.context(JOBS).surface
    rows = surface.events(session.credential, args.job_id, args.after, args.limit)
    page = {"limit": min(args.limit, 200), "nextCursor": None}
    return {"items": [event_view(row) for row in rows], "page": page}


def admin_resources(session: Session, _args: Any) -> Document:
    hardware = session.composition.hardware
    hardware.authorizer.authorize(session.credential)
    return {"data": hardware.preflight.current(RESOURCES_MAX_AGE)["resources"]}


def admin_governor(session: Session, _args: Any) -> Document:
    return {"data": session.context(JOBS).admin.governor(session.credential)}


def admin_metrics(session: Session, _args: Any) -> Document:
    """EPIC-069: the scheduler's aggregated metrics (administrators only)."""
    return {"data": session.context(JOBS).admin.metrics(session.credential)}


def admin_slos(session: Session, _args: Any) -> Document:
    """EPIC-069: the scheduler's SLOs and what violates them now (administrators only)."""
    return {"data": session.context(JOBS).admin.slos(session.credential)}


def jobs_diagnose(session: Session, args: Any) -> Document:
    """EPIC-069: why the job does not progress and the safe actions the caller may run."""
    return {"data": session.context(JOBS).surface.diagnose(session.credential, args.job_id)}


def jobs_progress(session: Session, args: Any) -> Document:
    """EPIC-069: the job's progress per stage and its ETA."""
    return {"data": session.context(JOBS).surface.progress(session.credential, args.job_id)}


def jobs_attempts(session: Session, args: Any) -> Document:
    """EPIC-069: the job's attempts by start time, its timeline."""
    surface = session.context(JOBS).surface
    rows, following = surface.attempts(session.credential, args.job_id, args.cursor, args.limit)
    page = {"limit": args.limit, "nextCursor": None if following is None else str(following)}
    return {"items": [attempt_view(row) for row in rows], "page": page}


def admin_quota(session: Session, args: Any) -> Document:
    """EPIC-068: a project's quota and its latest changes (administrators only)."""
    admin = session.context(JOBS).admin
    return {"data": quota_view(admin.quota(session.credential, args.project_id))}


HANDLERS: dict[str, Handler] = {
    "projects list": projects_list,
    "projects show": projects_show,
    "workspace roots": workspace_roots,
    "workspace ls": workspace_ls,
    "assets show": assets_show,
    "jobs show": jobs_show,
    "jobs items": jobs_items,
    "jobs events": jobs_events,
    "jobs attempts": jobs_attempts,
    "jobs progress": jobs_progress,
    "jobs diagnose": jobs_diagnose,
    "admin resources": admin_resources,
    "admin governor": admin_governor,
    "admin quota": admin_quota,
    "admin metrics": admin_metrics,
    "admin slos": admin_slos,
    "admin bundle": admin_bundle,  # EPIC-104 (exports.py)
}
# Columns of the text table of each list; resources print as fields.
TEXT: dict[str, tuple[str, ...]] = {
    "projects list": ("projectId", "name", "revision", "updatedAt"),
    "workspace roots": ("rootId", "name", "readOnly"),
    "workspace ls": ("entryId", "kind", "name", "sizeBytes"),
    "jobs items": ("position", "key", "state", "paused", "waitReason", "resultRef"),
    "jobs events": ("sequence", "type", "occurredAt"),
    "jobs attempts": ("number", "itemKey", "stage", "state", "priority", "durationSeconds"),
}
ARGUMENTS: dict[str, tuple[str, type]] = {
    "project_id": ("arg.project_id", UUID),
    "root_id": ("arg.root_id", UUID),
    "asset_id": ("arg.asset_id", UUID),
    "job_id": ("arg.job_id", UUID),
    "item_id": ("arg.item_id", UUID),
    "entry_id": ("arg.entry_id", str),
    "priority": ("arg.priority", str),
}
# Arguments that take one of a few values (EPIC-068: the job priority).
CHOICES: dict[str, tuple[str, ...]] = {"priority": ("low", "normal", "high")}
