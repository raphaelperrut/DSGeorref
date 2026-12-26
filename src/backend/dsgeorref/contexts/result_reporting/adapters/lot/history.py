"""The folder of the reports of a lot (EPIC-102 Lote 1, ADR-078 D1): `relatorio-N` with the
LEIA-ME.txt and the page as they were, and `relatorio.json` (`lot-report` 1.0.0), which names the
one before it by its SHA-256. Written whole or not at all, and never again.

A report that says the same as the last one is not another report. One that was altered or lost
is told in `problems`; it is never put right here, and it does not stop the delivery.
"""

import hashlib
import json
import shutil
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from dsgeorref.contexts.result_reporting.adapters.lot.inputs import read

BEFORE = "anterior"  # what the delivery had before there was a history
REPORT = "relatorio.json"


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def digest(document: Any) -> str:
    return sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode())


def named(paths: Sequence[Any]) -> list[dict[str, str]]:
    """The documents a report was made from, by name and content."""
    files = [Path(p) for p in paths if p]
    return [{"name": p.name, "sha256": sha256(p.read_bytes())} for p in files if p.is_file()]


def _number(folder: Path) -> int:
    tail = folder.name.removeprefix("relatorio-")
    return int(tail) if tail.isdigit() else 0


def _altered(folder: Path, report: Mapping[str, Any]) -> list[str]:
    found = []
    for name, sha in report["files"].items():
        file = folder / name
        if not file.is_file() or sha256(file.read_bytes()) != sha:
            found.append(f"{folder.name}/{name} foi alterado ou sumiu")
    return found


def earlier(folder: Path) -> tuple[list[tuple[dict[str, Any], str]], list[str]]:
    """The reports, oldest first, each with the SHA-256 of its document, and what is wrong."""
    found: list[tuple[dict[str, Any], str]] = []
    problems: list[str] = []
    folders = [p for p in folder.glob("relatorio-*") if _number(p) and p.is_dir()]
    for here in sorted(folders, key=_number):
        try:
            raw = (here / REPORT).read_bytes()
            report = dict(read(here / REPORT))
            problems += _altered(here, report)
            before = report["previous"]
            last = found[-1] if found else None
            said = None if before is None else (before["number"], before["sha256"])
            if said != (None if last is None else (last[0]["number"], last[1])):
                problems.append(f"{here.name} não continua o relatório anterior")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            problems.append(f"{here.name} ilegível: {type(error).__name__}")
            continue
        found.append((report, sha256(raw)))
    return found, problems


def keep_what_was(folder: Path, files: Sequence[Path]) -> None:
    """A delivery older than its history: its report is kept before it is written over."""
    there = [f for f in files if f.is_file()]
    if there and not folder.exists():
        (folder / BEFORE).mkdir(parents=True)
        for file in there:
            shutil.copy2(file, folder / BEFORE / file.name)


def free_number(folder: Path) -> int:
    """After every folder there is, also one that cannot be read."""
    return max((_number(p) for p in folder.glob("relatorio-*")), default=0) + 1


def save(folder: Path, report: Mapping[str, Any], files: Mapping[str, bytes]) -> Path:
    target = folder / f"relatorio-{report['number']}"
    if target.exists():
        raise FileExistsError(f"{target.name} já existe")
    making = folder / f".{target.name}"
    if making.exists():  # stopped in the middle
        shutil.rmtree(making)
    making.mkdir(parents=True)
    for name, raw in files.items():
        (making / name).write_bytes(raw)
    document = {**report, "files": {name: sha256(raw) for name, raw in files.items()}}
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    (making / REPORT).write_text(text, encoding="utf-8", newline="\n")
    making.rename(target)
    return target


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
