"""`dsgeorref ops lot-inventory FOLDER --profile FILE --out FILE [--analysis DIR]` (EPIC-103
Lote 1, ADR-077 D2, REQ-RMQ-002): what each file of a lot is, what still needs it, what it takes
on the disk and what making it again would cost.

FOLDER is the `-Saida` of `lote-completo.ps1` (with `onde`, `cbers`, `alternativas` and
`cascata*` in it) or one cascade alone. Nothing is opened but the small documents that say in
what state the lot is, and nothing is moved or removed. --analysis adds the kept analysis of
Brazil. --out, a new file, gets `lot-inventory` 1.0.0, one row per kind and one per file. A file
that no kind describes is `unknown`, and nobody may remove it. Exit 0 written; 1 unusable input.
"""

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..domain.persistence import (
    CLASSES,
    RETENTION,
    File,
    class_of,
    freed,
    kind_of,
    on_disk,
    parse_catalogue,
    redo_of,
)
from ..domain.profile import MosaicError
from .building import sha256_of, write_json

OK, UNUSABLE = 0, 1
INVENTORY_VERSION = "1.0.0"
CASCADE, ANALYSIS = "cascata", "analise"
DELIVERED = "_georref.render.json"


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _number(folder: Path) -> int:
    tail = folder.name.rpartition("-")[2]
    return int(tail) if tail.isdigit() else 1


def cascades(root: Path) -> list[Path]:
    """The cascades of the lot, oldest first; a folder may be one itself."""
    if (root / "rodada-0").is_dir():
        return [root]
    return sorted((p for p in root.glob(f"{CASCADE}*") if p.is_dir()), key=_number)


def _names(root: Path, runs: Sequence[Path]) -> set[str]:
    """Every photo the lot knows of, by the name of its file."""
    names: set[str] = set()
    for file in (root / "onde/mosaico/mosaico-relativo.json", root / "onde/posicoes.json"):
        if file.is_file():
            names |= {str(p["name"]) for p in _read(file)["photos"]}
    for run in runs:
        manifest = run / "rodada-0/manifesto.json"
        if manifest.is_file():
            targets = (a for a in _read(manifest)["assets"] if a["role"] == "target")
            names |= {Path(str(a["path"]).replace("\\", "/")).stem for a in targets}
    return names


def _searching(where: Path) -> bool:
    if not where.is_dir():
        return False
    positions = where / "posicoes.json"
    return not positions.is_file() or any(not g.get("mi") for g in _read(positions)["groups"])


def finished(run: Path) -> bool:
    return (run / "entrega/final/LEIA-ME.txt").is_file()


def state_of(root: Path) -> tuple[list[str], list[str]]:
    """In what the lot is, and the photos without a file."""
    runs = cascades(root)
    delivered = {
        p.name.removesuffix(DELIVERED)
        for run in runs for p in (run / "entrega/final").glob(f"*{DELIVERED}")
    }  # fmt: skip
    missing = sorted(_names(root, runs) - delivered)
    told = {
        "searching": _searching(root / "onde"),
        "fetching": (root / "cbers").is_dir() and not runs,
        "cascading": bool(runs) and not finished(runs[-1]),
        "missing": bool(missing),
    }
    return [name for name, yes in told.items() if yes], missing


def _walk(folder: Path, prefix: str) -> Iterable[File]:
    for here, folders, names in os.walk(folder):
        folders.sort()
        for name in sorted(names):
            path = Path(here) / name
            told = os.stat(path)  # not DirEntry.stat, which has no names on Windows
            relative = prefix + path.relative_to(folder).as_posix()
            body = (told.st_dev, told.st_ino)
            yield File(relative, told.st_size, body, max(1, told.st_nlink), told.st_mtime_ns)


def _files(root: Path, analysis: Path | None) -> list[File]:
    alone = cascades(root) == [root]
    found = list(_walk(root, f"{CASCADE}/" if alone else ""))
    if analysis is not None:
        if analysis.resolve().is_relative_to(root.resolve()):
            raise MosaicError("--analysis já está dentro da pasta do lote")
        found += _walk(analysis, f"{ANALYSIS}/")
    return found


def _row(
    kind: Mapping[str, Any], files: list[File], state: Sequence[str], present: Iterable[str],
    catalogue: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:  # fmt: skip
    size, name = on_disk(files), class_of(kind, state)
    redo = None if kind["redo"] is None else redo_of(kind, size, present, catalogue)
    return {
        "id": kind["id"], "class": name, "retention": RETENTION[name],
        "needed_because": [s for s in kind["needed_while"] if s in state],
        "made_from": list(kind["made_from"]),
        "feeds": [k["id"] for k in catalogue if kind["id"] in k["made_from"]],
        "files": len(files), "bytes": size, "freed_bytes": freed(files), "redo": redo,
    }  # fmt: skip


@dataclass(frozen=True)
class Lot:
    """What is in the folder of a lot, read and never changed."""

    profile: dict[str, str]
    catalogue: list[dict[str, Any]]
    state: list[str]
    missing: list[str]
    files: list[File]
    by_kind: dict[str, list[File]]  # `unknown` too

    def classes(self) -> dict[str, str]:
        """The class each kind that is there has now."""
        return {k["id"]: class_of(k, self.state) for k in self.catalogue if k["id"] in self.by_kind}


def read_lot(root: Path, options: Mapping[str, Any]) -> Lot:
    if not root.is_dir():
        raise MosaicError(f"pasta não encontrada: {root}")
    raw = Path(options["profile"])
    document = _read(raw)
    catalogue = parse_catalogue(document)
    state, missing = state_of(root)
    files = _files(root, Path(options["analysis"]) if options.get("analysis") else None)
    by_kind: dict[str, list[File]] = {}
    for file in files:
        kind = kind_of(file.path, catalogue)
        by_kind.setdefault("unknown" if kind is None else str(kind["id"]), []).append(file)
    profile = {"profile_id": document["profile_id"], "sha256": sha256_of(raw)}
    return Lot(profile, catalogue, state, missing, files, by_kind)


def _made(root: Path, options: Mapping[str, Any]) -> dict[str, Any]:
    lot = read_lot(root, options)
    of_kind = {"unknown": "unknown", **lot.classes()}
    kind_at = {f.path: name for name, these in lot.by_kind.items() for f in these}
    kinds = [_row(k, lot.by_kind[k["id"]], lot.state, lot.by_kind, lot.catalogue)
             for k in lot.catalogue if k["id"] in lot.by_kind]  # fmt: skip
    classes = {}
    for name in CLASSES:
        these = [f for f in lot.files if of_kind[kind_at[f.path]] == name]
        classes[name] = {
            "files": len(these), "bytes": on_disk(these), "freed_bytes": freed(these)
        }  # fmt: skip
    listed = [{"path": f.path, "bytes": f.bytes, "kind": kind_at[f.path],
               "class": of_kind[kind_at[f.path]]} for f in lot.files]  # fmt: skip
    return {
        "schema_version": INVENTORY_VERSION, "profile": lot.profile,
        "folder": str(root), "state": lot.state, "missing_photos": lot.missing,
        "bytes": on_disk(lot.files), "classes": classes, "kinds": kinds, "files": listed,
    }  # fmt: skip


def inventory_file(root: Path, options: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    """`options`: profile, out, analysis."""
    try:
        out = Path(options["out"])
        if out.exists():
            raise MosaicError(f"{out.name} já existe")
        made = _made(root, options)
        out.parent.mkdir(parents=True, exist_ok=True)
        write_json(out, made)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "problems": [f"entrada inutilizável: {error}"]}, UNUSABLE
    brief = {k: v for k, v in made.items() if k not in ("files", "schema_version", "profile")}
    return {"ok": True, "written": str(out), **brief}, OK
