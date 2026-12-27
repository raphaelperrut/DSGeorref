"""Which of the server's libraries are missing in this environment, one requirement per line.

The engine of the AI models is there too: when none is installed, the one for the NVIDIA card if
this computer has it, or the one for the processor.

Run before anything of the product is imported, so it uses the standard library alone. The
versions are the ones of pyproject.toml.
"""

import re
import shutil
import tomllib
from importlib import metadata
from pathlib import Path

NEEDED = ("alembic", "cryptography", "fastapi", "psycopg", "pydantic", "sqlalchemy", "uvicorn")
ENGINES = ("onnxruntime", "onnxruntime-gpu")
CPU = ("onnxruntime==1.32.0",)
CARD = ("onnxruntime-gpu[cuda,cudnn]==1.26.0", "nvidia-cudnn-cu12==9.10.2.21")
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


def engine() -> tuple[str, ...]:
    """Nothing when there is one: which it is was a choice of who installed it (infra/ai)."""
    for name in ENGINES:
        try:
            metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        return ()
    return CARD if shutil.which("nvidia-smi") else CPU


if __name__ == "__main__":
    for line in (*missing(Path(__file__).resolve().parents[2] / "pyproject.toml"), *engine()):
        print(line)
