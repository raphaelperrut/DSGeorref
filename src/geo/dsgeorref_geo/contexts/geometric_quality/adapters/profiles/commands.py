"""`dsgeorref ops quality-profile-*` (EPIC-025 Lote 2): a QualityProfile registry on disk.

A registry is a folder: `registry.json` (the hash-chained log) and `profiles/`, one
immutable document per `<id>@<version>.json`. Every path is confined to the folder.
- `quality-profile-init DIR --kind official|custom --id ID`: an empty registry.
- `quality-profile-register DIR FILE --by NAME --reason TEXT`: copies the profile in and
  appends `registered` (candidate in the official registry, active in a custom one).
- `quality-profile-retire DIR ID@VERSION --by NAME --reason TEXT`: appends `retired`.
- `quality-profile-list DIR`: every profile with its state, after replaying and checking
  the whole log and every document; also refuses files in `profiles/` the log never
  registered.
- `quality-profile-show DIR ID@VERSION`: the document, its state and its history.
Exit 0 ok; 3 refused transition or a registry with problems (nothing is written); 1
unusable input. Promotion (`promoted`) comes with the calibration tools (Lote 4).
"""

import json
import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...domain import registry as reg
from ...domain.registry.lifecycle import Loader
from ...domain.registry.log import Ref
from ...domain.sgv import SgvError, parse_sgv_profile

OK, PROBLEMS, UNUSABLE = 0, 3, 1
LOG = "registry.json"


class Unusable(ValueError):
    """The registry folder or an input file cannot be used at all."""


def _read(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unusable(f"{what} ilegível: {path.name}") from error


def _write(path: Path, document: Mapping[str, Any]) -> None:
    """Written whole or not at all: a temporary file replaces the old one."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def _loader(folder: Path) -> Loader:
    root = folder.resolve()

    def load(relative: str) -> Any:
        path = (root / relative).resolve()
        if root not in path.parents:
            raise SgvError(f"caminho fora do registro: {relative}")
        return _read(path, "perfil")

    return load


def _open(
    folder: Path,
) -> tuple[dict[str, Any], reg.Registry, dict[Ref, reg.Entry], list[str]]:
    document = _read(folder / LOG, "registro")
    try:
        registry = reg.parse_registry(document)
    except SgvError as error:
        raise Unusable(str(error)) from error
    entries, problems = reg.replay(registry, _loader(folder))
    known = {e.path for e in entries.values()}
    stray = sorted(
        f"profiles/{p.name}"
        for p in (folder / "profiles").glob("*.json")
        if f"profiles/{p.name}" not in known
    )
    problems += [f"arquivo fora do registro: {s}" for s in stray]
    return document, registry, entries, problems


def _row(entry: reg.Entry) -> dict[str, Any]:
    p = entry.profile
    return {
        "profile_id": p.profile_id,
        "profile_version": p.profile_version,
        "sha256": p.sha256,
        "state": entry.state,
        "origin": p.lineage.origin,
        "provisional": p.provisional,
        "calibrated": p.calibration is not None,
        "parent": None if p.lineage.parent is None else "@".join(p.lineage.parent[:2]),
    }


def _ref(entries: Mapping[Ref, reg.Entry], text: str) -> reg.Entry:
    found = [e for r, e in entries.items() if f"{r[0]}@{r[1]}" == text]
    if not found:
        raise SgvError(f"perfil não registrado: {text}")
    return found[0]


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _commit(folder: Path, document: Mapping[str, Any], event: Mapping[str, Any]) -> dict[str, Any]:
    """Appends the event only if the whole registry replays clean with it."""
    updated = reg.append(document, event)
    _, problems = reg.replay(reg.parse_registry(updated), _loader(folder))
    if problems:
        raise SgvError(problems[-1])
    _write(folder / LOG, updated)
    return updated


Report = tuple[dict[str, Any], int]


def _run(work: Callable[[], Report]) -> Report:
    try:
        return work()
    except Unusable as error:
        return {"ok": False, "problems": [str(error)]}, UNUSABLE
    except (SgvError, OSError) as error:
        return {"ok": False, "problems": [str(error)]}, PROBLEMS


def init_file(folder: Path, kind: str, registry_id: str) -> tuple[dict[str, Any], int]:
    def work() -> tuple[dict[str, Any], int]:
        if (folder / LOG).exists():
            raise Unusable(f"já existe um registro em {folder}")
        document = {
            "schema_version": reg.REGISTRY_SCHEMA_VERSION,
            "registry_id": registry_id,
            "kind": kind,
            "events": [],
        }
        try:
            reg.parse_registry(document)
        except SgvError as error:
            raise Unusable(str(error)) from error
        (folder / "profiles").mkdir(parents=True, exist_ok=True)
        _write(folder / LOG, document)
        return {"ok": True, "registry_id": registry_id, "kind": kind}, OK

    return _run(work)


def register_file(
    folder: Path, profile_path: Path, by: str, reason: str, at: str | None = None
) -> tuple[dict[str, Any], int]:
    def work() -> tuple[dict[str, Any], int]:
        document, _, _, problems = _open(folder)
        if problems:
            raise SgvError(f"registro com problemas: {problems[0]}")
        profile_doc = _read(profile_path, "perfil")
        profile = parse_sgv_profile(profile_doc)
        relative = f"profiles/{profile.profile_id}@{profile.profile_version}.json"
        target = folder / relative
        if target.exists():
            raise SgvError(f"já existe {relative}")
        _write(target, profile_doc)
        ref = {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        }
        event = {
            "at": at or _today(),
            "event": "registered",
            "profile": ref,
            "path": relative,
            "by": by,
            "reason": reason,
            "evidence": None,
        }
        try:
            _commit(folder, document, event)
        except SgvError:
            target.unlink()  # the copy goes with the refused event
            raise
        return {
            "ok": True,
            "registered": f"{profile.profile_id}@{profile.profile_version}",
            "sha256": profile.sha256,
        }, OK

    return _run(work)


def retire_file(
    folder: Path, ref: str, by: str, reason: str, at: str | None = None
) -> tuple[dict[str, Any], int]:
    def work() -> tuple[dict[str, Any], int]:
        document, _, entries, problems = _open(folder)
        if problems:
            raise SgvError(f"registro com problemas: {problems[0]}")
        entry = _ref(entries, ref)
        p = entry.profile
        target = {
            "profile_id": p.profile_id,
            "profile_version": p.profile_version,
            "sha256": p.sha256,
        }
        event = {
            "at": at or _today(),
            "event": "retired",
            "profile": target,
            "path": None,
            "by": by,
            "reason": reason,
            "evidence": None,
        }
        _commit(folder, document, event)
        return {"ok": True, "retired": ref}, OK

    return _run(work)


def list_file(folder: Path) -> tuple[dict[str, Any], int]:
    def work() -> tuple[dict[str, Any], int]:
        _, registry, entries, problems = _open(folder)
        report = {
            "ok": not problems,
            "registry_id": registry.registry_id,
            "kind": registry.kind,
            "events": len(registry.events),
            "profiles": [_row(e) for e in entries.values()],
            "problems": problems,
        }
        return report, OK if not problems else PROBLEMS

    return _run(work)


def show_file(folder: Path, ref: str) -> tuple[dict[str, Any], int]:
    def work() -> tuple[dict[str, Any], int]:
        _, _, entries, problems = _open(folder)
        entry = _ref(entries, ref)
        history = [
            {"seq": e.seq, "at": e.at, "event": e.event, "by": e.by, "reason": e.reason}
            for e in entry.history
        ]
        report = {
            "ok": not problems,
            **_row(entry),
            "history": history,
            "document": _loader(folder)(entry.path),
            "problems": problems,
        }
        return report, OK if not problems else PROBLEMS

    return _run(work)
