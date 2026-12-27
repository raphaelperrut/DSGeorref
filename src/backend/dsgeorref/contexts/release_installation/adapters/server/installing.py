"""Installs the server, step by step, and checks an installation (EPIC-113 Lote 1, ADR-079).

Running it again goes on from where it stopped: what is already done stays, accounts and
database included, and nothing is ever deleted.
"""

import secrets as random
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
from dsgeorref.contexts.release_installation.domain.server.config import (
    MADE,
    PATHS,
    ServerConfig,
    SetupError,
)

from . import certificate, database, files, models, serving

MIN_PASSWORD, MIN_USER, MAX_PASSWORD_BYTES = 12, 3, 256
RENEW_DAYS = 30
IDENTITY = "dsgeorref.contexts.identity_access"
Say = Callable[[str], None]


@dataclass(frozen=True)
class People:
    """Who the installation asks for; the passwords are never shown nor written."""

    administrator: str
    password: str = field(repr=False)
    postgres_user: str = "postgres"
    postgres_password: str = field(default="", repr=False)


def check_people(user: str, password: str) -> None:
    if user != user.strip() or len(user) < MIN_USER or "\x00" in user:
        raise SetupError("admin_user", minimum=MIN_USER)
    if len(password) < MIN_PASSWORD or len(password.encode()) > MAX_PASSWORD_BYTES:
        raise SetupError("admin_password", minimum=MIN_PASSWORD)


def path_problem(name: str, path: Path) -> str | None:
    """What a lot writes is made; what it reads must already be there."""
    if not path.is_absolute():
        return "path_absolute"
    if name in MADE:
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            return "path_create"
        return None
    return None if there(name, path) else "path_missing"


def check_paths(folder: Path | None, config: ServerConfig) -> None:
    """`folder`: of an installation going on, where the models the system still brings may miss."""
    for name in PATHS:
        path = Path(config.paths[name])
        later = folder is not None and models.pending(folder, name, path)
        problem = None if later else path_problem(name, path)
        if problem is not None:
            raise SetupError(problem, path=path, name=name)


def there(name: str, path: Path) -> bool:
    return path.is_file() if name == "mosaic" else path.is_dir()


def needs_postgres(folder: Path, config: ServerConfig) -> bool:
    """Whether PostgreSQL's own administrator is still needed, to make the database."""
    kept = files.read_secrets(folder)
    return kept is None or not database.answers(config.database, kept["database_password"])


def needs_administrator(folder: Path, config: ServerConfig) -> bool:
    kept = files.read_secrets(folder)
    return kept is None or not _administered(config, kept["database_password"])


def install(folder: Path, config: ServerConfig, people: People, say: Say) -> dict[str, Any]:
    if not folder.is_absolute():
        raise SetupError("path_absolute", path=folder)
    if needs_administrator(folder, config):
        check_people(people.administrator, people.password)
    check_paths(folder, config)
    folder.mkdir(parents=True, exist_ok=True)
    files.write_config(folder, config)  # the answers stay, even if the next step stops
    for name in models.MODELS:
        if Path(config.paths[name]) == models.place(folder, name):
            models.bring(folder, name, say)
    say("paths")
    kept = files.read_secrets(folder) or files.new_secrets(folder)
    password = kept["database_password"]
    if not database.answers(config.database, password):
        administrator = (people.postgres_user, people.postgres_password)
        database.create(config.database, password, administrator)
    database.migrate(config.database, password)
    say("database")
    days = certificate.days_left(folder, config.host)
    if days is None or days < RENEW_DAYS:
        certificate.make(folder, config.host)
    say("certificate")
    created = _administrator(folder, config, kept, people)
    say("administrator" if created else "administrator_kept")
    return {
        "ok": True,
        "folder": str(folder),
        "address": config.origin,
        "administrator_created": created,
        "certificate": str(folder / files.CERTIFICATE),
        "recovery": str(folder / files.RECOVERY) if created else None,
    }


def _administrator(
    folder: Path, config: ServerConfig, secrets: dict[str, str], people: People
) -> bool:
    """The first account, once: False when the installation already has its administrator."""
    if _administered(config, secrets["database_password"]):
        return False
    identity = import_module(f"{IDENTITY}.domain.local_identity.models")
    web = import_module(f"{IDENTITY}.domain.local_identity.web")
    accounts = import_module(f"{IDENTITY}.application.local_identity.accounts")

    def keep(_account: UUID, code: str) -> None:
        # Before the account is confirmed: without the code there is no account.
        files.private(folder / files.RECOVERY, f"{people.administrator}\n{code}\n".encode())

    composed = serving.composition(folder, config, secrets, keep)
    try:
        accounts.LocalAccounts(composed.tx).bootstrap(
            people.administrator,
            people.password,
            f"instalacao-{random.token_hex(16)}",
            web.Provenance(config.origin, "same-origin"),
            stage_recovery=keep,
        )
    except identity.Denied as error:
        (folder / files.RECOVERY).unlink(missing_ok=True)
        raise SetupError("administrator", reason=error.code) from None
    return True


def recover(folder: Path, code: str, password: str) -> str:
    """A new password for the administrator who has the recovery code; the code then changes.

    Being on the server with its secrets is the ceremony; the code is still required."""
    config, secrets = installed(folder)
    check_people("admin", password)
    identity = import_module(f"{IDENTITY}.domain.local_identity.models")
    recovery = import_module(f"{IDENTITY}.application.local_identity.recovery")
    composed = serving.composition(folder, config, secrets, None)
    with composed.tx.access.uow() as store:
        state = store.get("bootstrap", {"singleton": True})
        account = store.get("accounts", {"id": state["administrator_id"]}) if state else None
    if account is None:
        raise SetupError("not_installed", path=folder)
    ceremony = recovery.AdministrativeRecovery(composed.tx, lambda _account, _ceremony: True)
    try:
        following = ceremony.recover(account["id"], code.strip(), password, uuid4())
    except identity.Denied as error:
        refused = "recovery_same" if error.code == "password_policy_failed" else "recovery_code"
        raise SetupError(refused) from None
    files.private(folder / files.RECOVERY, f"{account['username']}\n{following}\n".encode())
    return str(account["username"])


def installed(folder: Path) -> tuple[ServerConfig, dict[str, str]]:
    config, secrets = files.read_config(folder), files.read_secrets(folder)
    if config is None or secrets is None:
        raise SetupError("not_installed", path=folder)
    return config, secrets


def _listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _administered(config: ServerConfig, password: str) -> bool:
    try:
        with psycopg.connect(database.dsn(config.database, password), connect_timeout=10) as c:
            row = c.execute("SELECT state = 'completed' FROM identity.bootstrap").fetchone()
    except psycopg.Error:
        return False
    return row is not None and bool(row[0])


def check(folder: Path) -> tuple[dict[str, Any], int]:
    """Exit 0 everything in place, 3 something is missing; whether it is on is only told."""
    config, secrets = installed(folder)
    password = secrets["database_password"]
    days = certificate.days_left(folder, config.host)
    found = {
        "database": database.answers(config.database, password),
        "administrator": _administered(config, password),
        "certificate": days is not None and days > 0,
        **{f"path_{name}": there(name, Path(config.paths[name])) for name in PATHS},
    }
    ok = all(found.values())
    report = {
        "ok": ok,
        "address": config.origin,
        "running": _listening(config.port),
        "certificate_days": days,
        "checks": found,
        "problems": [name for name, good in found.items() if not good],
    }
    return report, 0 if ok else 3


def run(folder: Path, say: Say) -> None:
    """Serve until stopped; `say` gets the address once nothing is in the way."""
    config, secrets = installed(folder)
    if _listening(config.port):
        raise SetupError("port_taken", port=config.port)
    if not database.answers(config.database, secrets["database_password"]):
        raise SetupError("database_off")
    if certificate.days_left(folder, config.host) is None:
        raise SetupError("certificate")
    database.migrate(config.database, secrets["database_password"])
    say(config.origin)
    serving.serve(folder, config, secrets)
