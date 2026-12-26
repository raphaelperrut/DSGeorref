"""The files of an installation, in one folder outside the repository.

`servidor.json` can be read and shown; `segredos.json`, `certificado.key` and the recovery
code of the administrator are written for the account that runs the server alone.
"""

import json
import os
import secrets
import subprocess
from pathlib import Path
from typing import Any

from dsgeorref.contexts.release_installation.domain.server.config import (
    ServerConfig,
    SetupError,
    parse,
)

CONFIG, SECRETS = "servidor.json", "segredos.json"
CERTIFICATE, KEY = "certificado.cer", "certificado.key"
RECOVERY = "recuperacao-do-administrador.txt"
KEYS = ("database_password", "replay_key", "throttle_key")


def private(path: Path, content: bytes) -> None:
    """Write whole or not at all, closed to the other accounts before it has any content."""
    beside = path.with_name(f".{path.name}.novo")
    beside.unlink(missing_ok=True)
    descriptor = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _binary(), 0o600)
    try:
        close(beside)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
    except BaseException:
        beside.unlink(missing_ok=True)
        raise
    beside.replace(path)


def _binary() -> int:
    return getattr(os, "O_BINARY", 0)


def close(path: Path) -> None:
    """On Windows the permission bits are not enough: only this account and the system."""
    if os.name != "nt":
        return
    user = f"{os.environ.get('USERDOMAIN', '.')}\\{os.environ['USERNAME']}"
    command = ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F", "*S-1-5-18:F"]
    done = subprocess.run(command, capture_output=True, check=False)  # nosec B603
    if done.returncode != 0:
        raise SetupError("private", path=path)


def read_config(folder: Path) -> ServerConfig | None:
    """None when nothing is installed there yet."""
    try:
        document = json.loads((folder / CONFIG).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise SetupError("config") from None
    return parse(document)


def write_config(folder: Path, config: ServerConfig) -> None:
    text = json.dumps(config.document(), indent=2, ensure_ascii=False) + "\n"
    beside = folder / f".{CONFIG}.novo"
    beside.write_text(text, encoding="utf-8")
    beside.replace(folder / CONFIG)


def read_secrets(folder: Path) -> dict[str, str] | None:
    try:
        document: Any = json.loads((folder / SECRETS).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise SetupError("secrets") from None
    if (
        not isinstance(document, dict)
        or set(document) != set(KEYS)
        or not all(isinstance(v, str) and len(v) >= 32 for v in document.values())
    ):
        raise SetupError("secrets")
    return document


def new_secrets(folder: Path) -> dict[str, str]:
    """Made here, never typed and never shown."""
    made = {
        "database_password": secrets.token_urlsafe(32),
        "replay_key": secrets.token_hex(32),
        "throttle_key": secrets.token_hex(32),
    }
    private(folder / SECRETS, (json.dumps(made, indent=2) + "\n").encode())
    return made
