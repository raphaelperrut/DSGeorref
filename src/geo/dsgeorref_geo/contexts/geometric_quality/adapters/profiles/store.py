"""A QualityProfile registry folder on disk: reading, writing and opening it (EPIC-025).

Every path is confined to the folder; a document is written whole or not at all; a custom
registry opens only together with a clean official registry, against which every clone is
checked.
"""

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...domain import registry as reg
from ...domain.registry.lifecycle import Loader
from ...domain.registry.log import Ref
from ...domain.sgv import SgvError

OK, PROBLEMS, UNUSABLE = 0, 3, 1


LOG = "registry.json"


class Unusable(ValueError):
    """The registry folder or an input file cannot be used at all."""


def read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unusable(f"{what} ilegível: {path.name}") from error


def write_json(path: Path, document: Mapping[str, Any]) -> None:
    """Written whole or not at all: a temporary file replaces the old one."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def loader(folder: Path) -> Loader:
    root = folder.resolve()

    def load(relative: str) -> Any:
        path = (root / relative).resolve()
        if root not in path.parents:
            raise SgvError(f"caminho fora do registro: {relative}")
        return read_json(path, "perfil")

    return load


Parents = Mapping[Ref, reg.Entry] | None


def _official(official: Path) -> dict[Ref, reg.Entry]:
    """The official registry a custom one is checked against: clean, or unusable."""
    opened = open_registry(official)
    registry, entries, problems = opened.registry, opened.entries, opened.problems
    if registry.kind != "official" or problems:
        raise Unusable(f"--official não é um registro oficial limpo: {official}")
    return entries


@dataclass(frozen=True)
class Opened:
    document: dict[str, Any]
    registry: reg.Registry
    entries: dict[Ref, reg.Entry]
    problems: list[str]
    parents: Parents


def open_registry(folder: Path, official: Path | None = None) -> Opened:
    document = read_json(folder / LOG, "registro")
    try:
        registry = reg.parse_registry(document)
    except SgvError as error:
        raise Unusable(str(error)) from error
    parents: Parents = None
    if registry.kind == "custom":
        if official is None:
            raise Unusable("um registro custom se confere junto com o oficial: use --official")
        parents = _official(official)
    entries, problems = reg.replay(registry, loader(folder), parents)
    known = {e.path for e in entries.values()}
    stray = sorted(
        f"profiles/{p.name}"
        for p in (folder / "profiles").glob("*.json")
        if f"profiles/{p.name}" not in known
    )
    problems += [f"arquivo fora do registro: {s}" for s in stray]
    return Opened(document, registry, entries, problems, parents)


def find_entry(entries: Mapping[Ref, reg.Entry], text: str) -> reg.Entry:
    found = [e for r, e in entries.items() if f"{r[0]}@{r[1]}" == text]
    if not found:
        raise SgvError(f"perfil não registrado: {text}")
    return found[0]


def today() -> str:
    return datetime.now(UTC).date().isoformat()


Report = tuple[dict[str, Any], int]


def guarded(work: Callable[[], Report]) -> Report:
    try:
        return work()
    except Unusable as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    except (SgvError, OSError) as error:
        return {"ok": False, "problems": [str(error)]}, PROBLEMS
