"""What may leave a lot, in what order, and what making it again takes (EPIC-103 Lote 2, ADR-077
D4, REQ-RMQ-004).

Only `disposable` files leave without being named; `recomputable` ones leave when a person says
so. Nothing else can be chosen, whatever is asked. With a quota (so many bytes to give back),
what costs least to make again goes first: the disposable, then what this computer can redo,
the quicker first, then what has to be downloaded; a file whose removal gives nothing back,
because it has another name, is left alone.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import inf
from typing import Any

from .persistence import File, freed, matches, on_disk, redo_of
from .profile import MosaicError

REMOVABLE = ("disposable", "recomputable")
Kinds = Sequence[Mapping[str, Any]]


@dataclass(frozen=True)
class Wish:
    recomputable: bool = False  # these too
    kinds: tuple[str, ...] = ()  # only these; naming one is asking for it
    keep: tuple[str, ...] = ()  # patterns of what stays
    free_bytes: int | None = None  # stop when this much is given back


def allowed(wish: Wish, classes: Mapping[str, str], catalogue: Kinds) -> list[str]:
    """The kinds that may leave, from the class each that is there has now."""
    unknown = sorted(set(wish.kinds) - {k["id"] for k in catalogue})
    if unknown:
        raise MosaicError(f"tipo desconhecido: {', '.join(unknown)}")
    held = sorted(k for k in wish.kinds if classes.get(k, REMOVABLE[0]) not in REMOVABLE)
    if held:
        raise MosaicError(f"não pode sair: {', '.join(f'{k} ({classes[k]})' for k in held)}")
    if wish.kinds:
        return [k for k in classes if k in wish.kinds]
    wanted = REMOVABLE if wish.recomputable else REMOVABLE[:1]
    return [k for k, name in classes.items() if name in wanted]


def _price(kind: Mapping[str, Any], name: str) -> tuple[int, bool, float, str]:
    minutes = kind["redo"]["minutes_per_gb"]
    return (REMOVABLE.index(name), bool(kind["redo"]["download"]),
            inf if minutes is None else float(minutes), str(kind["id"]))  # fmt: skip


def _bodies(files: Iterable[File]) -> list[list[File]]:
    """The names of each body, the largest body first."""
    found: dict[tuple[int, int], list[File]] = {}
    for file in files:
        found.setdefault(file.body, []).append(file)
    return sorted(found.values(), key=lambda g: (-g[0].bytes, g[0].path))


def _enough(files: list[File], left: int) -> list[File]:
    chosen: list[File] = []
    for group in _bodies(files):
        if left <= 0:
            break
        if freed(group):
            chosen += group
            left -= group[0].bytes
    return chosen


def choose(
    files: Mapping[str, list[File]], classes: Mapping[str, str], catalogue: Kinds, wish: Wish
) -> list[tuple[Mapping[str, Any], list[File]]]:
    """The files that leave, by kind, in the order they do."""
    by_id = {k["id"]: k for k in catalogue}
    names = sorted(allowed(wish, classes, catalogue), key=lambda k: _price(by_id[k], classes[k]))
    found, given = [], 0
    for name in names:
        these = [f for f in files[name] if not matches(f.path, wish.keep)]
        if wish.free_bytes is not None:
            these = _enough(these, wish.free_bytes - given)
            given += freed(these)
        if these:
            found.append((by_id[name], these))
    return found


def _inputs_first(names: Collection[str], catalogue: Kinds) -> list[str]:
    by_id = {k["id"]: k for k in catalogue}
    order: list[str] = []

    def visit(name: str) -> None:
        if name in order:
            return
        for source in by_id[name]["made_from"]:
            visit(source)
        order.append(name)

    for name in sorted(names):
        visit(name)
    return order


def redo_plan(
    chosen: Sequence[tuple[Mapping[str, Any], list[File]]],
    files: Mapping[str, list[File]],
    catalogue: Kinds,
) -> list[dict[str, Any]]:
    """How to have it all back: what each kind is made from comes before it, also what was not
    there any more before this (`already_gone`, whose size nobody knows)."""
    leaving = {str(kind["id"]): these for kind, these in chosen}
    by_id = {k["id"]: k for k in catalogue}
    whole = {name for name, these in leaving.items() if len(these) == len(files[name])}
    present = set(files) - whole
    gone = {
        source
        for kind, these in chosen
        for source in redo_of(kind, on_disk(these), present, catalogue)["first"]
        if source not in leaving
    }
    steps = []
    for name in _inputs_first([*leaving, *gone], catalogue):
        if name in leaving:
            told = redo_of(by_id[name], on_disk(leaving[name]), present, catalogue)
            told.pop("first")
            steps.append({"kind": name, **told, "already_gone": False})
        elif name in gone:
            steps.append({"kind": name, "by": by_id[name]["redo"]["by"], "minutes": None,
                          "download_bytes": None, "already_gone": True})  # fmt: skip
    return steps
