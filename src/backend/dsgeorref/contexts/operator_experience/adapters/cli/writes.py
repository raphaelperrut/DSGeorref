"""The commands that change state (EPIC-020 Lote 2): each one runs its REST command.

Every command sends an Idempotency-Key: a new one per call, or `--idempotency-key` to
repeat a call safely (the server replays the first outcome for the same key and body).
The body printed by `--json` is the REST success body of the operation.
"""

import uuid
from typing import Any

from dsgeorref.contexts.job_orchestration.application.jobs.views import (
    accepted,
    job_view,
    quota_view,
)
from dsgeorref.contexts.project_workspace.application.catalog.assets import asset_view
from dsgeorref.contexts.project_workspace.application.catalog.projects import view

from .session import JOBS, WORKSPACE, CliError, Session

Document = dict[str, Any]


def idempotency_key(args: Any) -> str:
    given = getattr(args, "idempotency_key", None)
    if given is None:
        return f"cli-{uuid.uuid4().hex}"
    if not 16 <= len(given) <= 128 or not given.strip():
        raise CliError("validation_failed")
    return str(given)


def _defaults(text: str | None) -> Document | None:
    """`ast10,2.54,1960` as the API takes it; what is wrong with it the service says."""
    if text is None:
        return None
    try:
        kind, metres, decade = text.split(",")
        return {"photoType": kind.strip(), "gsdMeters": float(metres), "decade": int(decade)}
    except ValueError as error:
        raise CliError("validation_failed") from error


def projects_create(session: Session, args: Any) -> Document:
    projects = session.context(WORKSPACE).projects
    row = projects.create(
        session.credential,
        idempotency_key(args),
        args.name,
        args.description,
        _defaults(args.defaults),
    )
    return {"data": view(row)}


def projects_update(session: Session, args: Any) -> Document:
    changes: Document = {
        field: getattr(args, field)
        for field in ("name", "description")
        if getattr(args, field) is not None
    }
    if args.defaults is not None:
        changes["defaults"] = _defaults(args.defaults)
    projects = session.context(WORKSPACE).projects
    row = projects.update(
        session.credential, args.project_id, idempotency_key(args), args.revision, changes
    )
    return {"data": view(row)}


def assets_add(session: Session, args: Any) -> Document:
    """Ingestion (EPIC-012): register a workspace entry as an asset of the project."""
    workspace = session.context(WORKSPACE).workspace
    row = workspace.register(
        session.credential, args.project_id, idempotency_key(args), args.entry_id, args.sha256
    )
    return {"data": asset_view(row)}


def jobs_create(session: Session, args: Any) -> Document:
    surface = session.context(JOBS).surface
    row = surface.create(
        session.credential, args.project_id, idempotency_key(args), args.plan, args.mode
    )
    return {"data": job_view(row)}


def _command(name: str) -> Any:
    def run(session: Session, args: Any) -> Document:
        surface = session.context(JOBS).surface
        row = getattr(surface, name)(session.credential, args.job_id, idempotency_key(args))
        return {"data": accepted(row, name)}

    run.__name__ = f"jobs_{name}"
    return run


def _item_command(name: str) -> Any:
    """A command on one image of a job: cancel, pause or resume (EPIC-018, EPIC-067)."""

    def run(session: Session, args: Any) -> Document:
        surface = session.context(JOBS).surface
        command = getattr(surface, f"{name}_item")
        row = command(session.credential, args.job_id, args.item_id, idempotency_key(args))
        return {"data": accepted(row, f"{name}_item")}

    run.__name__ = f"jobs_{name}_item"
    return run


def jobs_priority(session: Session, args: Any) -> Document:
    """EPIC-068: an administrator sets a job's priority."""
    surface = session.context(JOBS).surface
    key = idempotency_key(args)
    row = surface.set_priority(session.credential, args.job_id, args.priority, key)
    return {"data": accepted(row, "priority")}


def admin_set_quota(session: Session, args: Any) -> Document:
    """EPIC-068: an administrator sets a project's quota; no limit given is the global one."""
    admin = session.context(JOBS).admin
    key = idempotency_key(args)
    row = admin.set_quota(session.credential, args.project_id, args.share, args.max_stages, key)
    return {"data": quota_view(row)}


WRITES = {
    "projects create": projects_create,
    "projects update": projects_update,
    "assets add": assets_add,
    "jobs create": jobs_create,
    "jobs cancel": _command("cancel"),
    "jobs resume": _command("resume"),
    "jobs pause": _command("pause"),
    "jobs priority": jobs_priority,
    "jobs cancel-item": _item_command("cancel"),
    "jobs pause-item": _item_command("pause"),
    "jobs resume-item": _item_command("resume"),
    "admin set-quota": admin_set_quota,
}
