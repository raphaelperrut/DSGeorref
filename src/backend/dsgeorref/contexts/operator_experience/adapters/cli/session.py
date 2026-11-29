"""What one CLI call runs on: the caller's token and the shared composition (EPIC-020).

The token comes from DSGEOREF_TOKEN or from the file DSGEOREF_TOKEN_FILE, never from
the command line. The composition is the one the development app runs on, built only
when a command needs it, so `--help` and `language` work without a database.
"""

import os
import stat
from collections.abc import Callable, Mapping
from typing import Any

from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from dsgeorref.contexts.project_workspace.application.catalog.ports import Credential
from dsgeorref.contexts.project_workspace.domain.catalog.model import CatalogError

WORKSPACE = "dsgeorref.contexts.project_workspace.adapters.catalog"
JOBS = "dsgeorref.contexts.job_orchestration.adapters.http"
# A token is a short line; a larger file is not a token file.
TOKEN_FILE_LIMIT = 4096
EXIT_CODES = {
    "internal_error": 1,
    "validation_failed": 2,
    "unauthorized": 3,
    "forbidden": 4,
    "not_found": 5,
    "conflict": 6,
    "precondition_failed": 6,
    "rate_limited": 7,
}


class CliError(Exception):
    """A public error code (the REST Problem code) and the catalog key of its message."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(code)
        self.code, self.message = code, message or f"error.{code}"

    @property
    def exit_code(self) -> int:
        return EXIT_CODES.get(self.code, 1)


def read_token(env: Mapping[str, str]) -> str:
    value, path = env.get("DSGEOREF_TOKEN"), env.get("DSGEOREF_TOKEN_FILE")
    if value and path:
        raise CliError("unauthorized", "error.token_both")
    if path:
        value = _token_file(path)
    if not value or any(char.isspace() for char in value):
        raise CliError("unauthorized", "error.token_missing")
    return value


def _token_file(path: str) -> str:
    """Open without following a link, then check what was opened (no check-then-use race)."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise CliError("unauthorized", "error.token_file")
            raw = handle.read(TOKEN_FILE_LIMIT + 1)
        if len(raw) > TOKEN_FILE_LIMIT:
            raise CliError("unauthorized", "error.token_file")
        return raw.decode("utf-8").strip()
    except (OSError, UnicodeDecodeError):
        raise CliError("unauthorized", "error.token_file") from None


def development_composition() -> Any:
    from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import (
        compose_development,
    )

    return compose_development()


class Session:
    def __init__(
        self, env: Mapping[str, str], compose: Callable[[], Any] = development_composition
    ) -> None:
        self.env, self._compose, self._composition = env, compose, None

    @property
    def credential(self) -> Credential:
        return Credential(read_token(self.env), "pat")

    @property
    def composition(self) -> Any:
        if self._composition is None:
            try:
                self._composition = self._compose()
            except Exception:
                # Never echo connection details or keys.
                raise CliError("internal_error", "error.configuration") from None
        return self._composition

    def context(self, module: str) -> Any:
        context = self.composition.contexts.get(module)
        if context is None:
            raise CliError("internal_error", "error.configuration")
        return context


def public(error: Exception, session: Session) -> CliError:
    """The same Problem code the REST adapter would answer."""
    if isinstance(error, CliError):
        return error
    if isinstance(error, Denied):
        return CliError(error.code)
    if isinstance(error, CatalogError):
        return CliError(error.public)
    if isinstance(error, JobError):
        try:
            mapping = session.context(JOBS).contract["errors"]["map"]
        except CliError:
            return CliError("internal_error")
        return CliError(mapping.get(error.code, "internal_error"))
    return CliError("internal_error")
