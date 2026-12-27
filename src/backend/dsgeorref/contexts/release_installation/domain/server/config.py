"""What an installation of the server is (EPIC-113 Lote 1, ADR-079): `servidor.json`.

No secret is here: the database password, the keys and the certificate's key stay in files of
their own, that only the account of the server reads.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

VERSION = "1.0.0"
LANGUAGES = ("pt-BR", "en")
# What the scripts of a lot read and write (infra/lots). The first two are made when missing.
MADE = ("output", "analysis")
PATHS = (*MADE, "mosaic", "terrain", "sparse_model", "semidense_model")
NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")
# A computer's name or an IPv4 address, as typed in the browser.
HOST = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?")


class SetupError(Exception):
    """A reason to stop, as the code of a message in the person's language."""

    def __init__(self, code: str, **values: Any) -> None:
        super().__init__(code)
        self.code, self.values = code, values


@dataclass(frozen=True)
class Database:
    host: str
    port: int
    name: str
    user: str


@dataclass(frozen=True)
class ServerConfig:
    language: str
    host: str
    port: int
    paths: Mapping[str, str]
    database: Database

    @property
    def origin(self) -> str:
        """The one address the server answers at; the default port is not written."""
        return f"https://{self.host}" + ("" if self.port == 443 else f":{self.port}")

    def document(self) -> dict[str, Any]:
        return {
            "schema_version": VERSION,
            "language": self.language,
            "address": {"host": self.host, "port": self.port},
            "paths": {name: self.paths[name] for name in PATHS},
            "database": {
                "host": self.database.host,
                "port": self.database.port,
                "name": self.database.name,
                "user": self.database.user,
            },
        }


def _port(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= 65535:
        raise SetupError("port", value=value)
    return value


def _text(value: Any, pattern: re.Pattern[str], code: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise SetupError(code, value=value)
    return value


def parse(document: Any) -> ServerConfig:
    """Fail closed: an unknown version, field or value is not guessed."""
    keys = {"schema_version", "language", "address", "paths", "database"}
    if not isinstance(document, dict) or set(document) != keys:
        raise SetupError("config")
    address, paths, database = (document[k] for k in ("address", "paths", "database"))
    shapes = (
        (address, {"host", "port"}),
        (paths, set(PATHS)),
        (database, {"host", "port", "name", "user"}),
    )
    if document["schema_version"] != VERSION or any(
        not isinstance(part, dict) or set(part) != names for part, names in shapes
    ):
        raise SetupError("config")
    if document["language"] not in LANGUAGES:
        raise SetupError("language", value=document["language"])
    if not all(isinstance(path, str) and path for path in paths.values()):
        raise SetupError("config")
    if database["host"] not in ("127.0.0.1", "localhost"):
        raise SetupError("database_host", value=database["host"])
    return ServerConfig(
        document["language"],
        _text(address["host"], HOST, "host"),
        _port(address["port"]),
        dict(paths),
        Database(
            database["host"],
            _port(database["port"]),
            _text(database["name"], NAME, "database_name"),
            _text(database["user"], NAME, "database_name"),
        ),
    )
