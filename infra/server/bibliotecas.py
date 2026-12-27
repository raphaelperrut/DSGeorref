"""Which of the server's libraries are missing in this environment, one requirement per line.

Run before anything of the product is imported, so it uses the standard library alone. The
versions are the ones of pyproject.toml.
"""

import re
import tomllib
from importlib import metadata
from pathlib import Path

NEEDED = ("alembic", "cryptography", "fastapi", "psycopg", "pydantic", "sqlalchemy", "uvicorn")
PIN = re.compile(r"([A-Za-z0-9_-]+)(\[[a-z]+\])?==(.+)")


def missing(pyproject: Path) -> list[str]:
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    found = []
    for requirement in project["dependencies"]:
        match = PIN.fullmatch(requirement)
        if match is None or match[1].lower() not in NEEDED:
            continue
        try:
            here = metadata.version(match[1]) == match[3]
            if match[2] and match[1] == "psycopg":
                metadata.version("psycopg-binary")
        except metadata.PackageNotFoundError:
            here = False
        if not here:
            found.append(requirement)
    return found


if __name__ == "__main__":
    for line in missing(Path(__file__).resolve().parents[2] / "pyproject.toml"):
        print(line)
