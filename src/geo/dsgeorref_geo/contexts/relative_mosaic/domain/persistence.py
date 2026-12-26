"""What each file of a lot is worth keeping for (EPIC-103 Lote 1, ADR-077 D2, REQ-RMQ-002).

Five classes:

- `authoritative`: the delivery, the points and the reports. Never to be removed;
- `needed`: something may still ask for it, in the state the lot is in now;
- `recomputable`: nothing asks for it now, and the system can make it (or download it) again;
- `disposable`: what the lot removes by itself when it ends;
- `unknown`: no kind says what it is, so nobody may remove it.

A kind of the catalogue has the class of its files once nobody needs them, and the states in
which they are `needed`. The state is read from the lot, not told by anyone.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from .profile import MosaicError

CATALOGUE_VERSION = "1.0.0"
CLASSES = ("authoritative", "needed", "recomputable", "disposable", "unknown")
RESTING = ("authoritative", "recomputable", "disposable")  # what a kind may be at rest
STATES = ("searching", "fetching", "cascading", "missing")
RETENTION = {
    "authoritative": "always",
    "needed": "while_needed",
    "recomputable": "until_ordered",
    "disposable": "end_of_lot",
    "unknown": "always",
}
KIND = {"id", "match", "class", "needed_while", "made_from", "redo"}
REDO = {"by", "minutes_per_gb", "download"}


def _redo(row: Mapping[str, Any], where: str) -> None:
    redo = row["redo"]
    if row["class"] == "authoritative":
        if redo is not None or row["needed_while"]:
            raise MosaicError(f"{where}: o que é definitivo não se refaz nem depende do estado")
        return
    if not isinstance(redo, dict) or set(redo) != REDO or not str(redo["by"]).strip():
        raise MosaicError(f"{where}: redo com {', '.join(sorted(REDO))}")
    minutes = redo["minutes_per_gb"]
    fine = minutes is None or (isinstance(minutes, (int, float)) and minutes >= 0)
    if not fine or not isinstance(redo["download"], bool):
        raise MosaicError(f"{where}: redo com um valor que não serve")


def _kind(row: Mapping[str, Any], known: set[str], where: str) -> dict[str, Any]:
    name = f"{where}: {row.get('id')}"
    if not set(row) >= KIND or set(row) - KIND - {"note"} or not row["match"]:
        raise MosaicError(f"{name}: chaves {', '.join(sorted(KIND))}")
    if row["class"] not in RESTING or not set(row["needed_while"]) <= set(STATES):
        raise MosaicError(f"{name}: class ou needed_while desconhecido")
    if not set(row["made_from"]) <= known:
        raise MosaicError(f"{name}: made_from cita um tipo que não existe")
    _redo(row, name)
    return dict(row)


def parse_catalogue(document: Any) -> list[dict[str, Any]]:
    where = "catálogo de persistência"
    head = {"schema_version", "profile_id", "kinds"}
    if not isinstance(document, dict) or not head <= set(document):
        raise MosaicError(f"{where}: chaves {', '.join(sorted(head))} (e provisional, note)")
    if set(document) - head - {"provisional", "note"}:
        raise MosaicError(f"{where}: chave desconhecida")
    kinds = document["kinds"]
    if document["schema_version"] != CATALOGUE_VERSION or not kinds:
        raise MosaicError(f"{where}: schema_version {CATALOGUE_VERSION} e ao menos um tipo")
    known = {str(k.get("id")) for k in kinds}
    if len(known) != len(kinds):
        raise MosaicError(f"{where}: id repetido")
    return [_kind(row, known, where) for row in kinds]


@lru_cache(maxsize=512)
def _pattern(glob: str) -> re.Pattern[str]:
    """`**/` any folders, `*` within one name. Windows does not tell upper from lower case."""
    text = re.escape(glob).replace(r"\*\*/", "(?:[^/]+/)*").replace(r"\*\*", ".*")
    return re.compile(text.replace(r"\*", "[^/]*"), re.IGNORECASE)


def matches(path: str, globs: Iterable[str]) -> bool:
    return any(_pattern(glob).fullmatch(path) for glob in globs)


def kind_of(path: str, catalogue: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The first kind that names this path (from the folder of the lot, with `/`)."""
    for row in catalogue:
        if matches(path, row["match"]):
            return row
    return None


def class_of(kind: Mapping[str, Any] | None, state: Iterable[str]) -> str:
    if kind is None:
        return "unknown"
    return "needed" if set(kind["needed_while"]) & set(state) else str(kind["class"])


@dataclass(frozen=True)
class File:
    path: str  # from the folder of the lot
    bytes: int
    body: tuple[int, int]  # device and number: two names of one file share it
    names: int  # how many names that body has, here or anywhere
    changed: int = 0  # when, in nanoseconds


def on_disk(files: Iterable[File]) -> int:
    """What these take: a file with two names is there once."""
    return sum({f.body: f.bytes for f in files}.values())


def freed(files: Iterable[File]) -> int:
    """What removing these gives back: nothing for a body that keeps a name elsewhere."""
    seen: dict[tuple[int, int], list[File]] = {}
    for file in files:
        seen.setdefault(file.body, []).append(file)
    return sum(group[0].bytes for group in seen.values() if len(group) >= group[0].names)


def redo_of(
    kind: Mapping[str, Any],
    size: int,
    present: Iterable[str],
    catalogue: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """What making it again would take, and which of the kinds it comes from are gone too."""
    redo, there = kind["redo"], set(present)
    minutes = redo["minutes_per_gb"]
    by_id = {k["id"]: k for k in catalogue}
    first: list[str] = []
    todo = list(kind["made_from"])
    while todo:
        name = todo.pop(0)
        if name in there or name in first:
            continue
        first.append(name)
        todo += by_id[name]["made_from"]
    return {
        "by": redo["by"],
        "minutes": None if minutes is None else round(minutes * size / 1024**3, 1),
        "download_bytes": size if redo["download"] else 0,
        "first": first,
    }
