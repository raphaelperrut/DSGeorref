"""Commands whose output is a file to keep, not a table to read (EPIC-104)."""

from typing import Any

from .session import JOBS, Session

Document = dict[str, Any]


def admin_bundle(session: Session, args: Any) -> Document:
    """A job's scheduler decisions, redacted and signed (administrators only, ADR-061);
    with --json it is the file `ops replay` reads."""
    return {"data": session.context(JOBS).admin.scheduler_bundle(session.credential, args.job_id)}
