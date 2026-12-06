"""`dsgeorref ops quality-profile-*` (EPIC-025 Lotes 2 and 3): a QualityProfile registry.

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
A custom registry is always opened with `--official OFFICIAL_DIR`: every clone in it is
checked against its parent there (cloning.py builds new clones).
Exit 0 ok; 3 refused transition or a registry with problems (nothing is written); 1
unusable input. Promotion (`promoted`) comes with the calibration tools (Lote 4).
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain import registry as reg
from ...domain.sgv import SgvError, parse_sgv_profile
from .store import (
    LOG,
    OK,
    PROBLEMS,
    Opened,
    Parents,
    Report,
    Unusable,
    find_entry,
    guarded,
    loader,
    open_registry,
    read_json,
    today,
    write_json,
)


def _row(entry: reg.Entry, parents: Parents = None) -> dict[str, Any]:
    """A clone also shows its parent's state: a retired parent is worth seeing."""
    p = entry.profile
    parent = (parents or {}).get(p.lineage.parent or ("", "", ""))
    return {
        "profile_id": p.profile_id,
        "profile_version": p.profile_version,
        "sha256": p.sha256,
        "state": entry.state,
        "origin": p.lineage.origin,
        "provisional": p.provisional,
        "calibrated": p.calibration is not None,
        "parent": None if p.lineage.parent is None else "@".join(p.lineage.parent[:2]),
        **({"parent_state": parent.state} if parent else {}),
    }


def commit_event(folder: Path, opened: Opened, event: Mapping[str, Any]) -> dict[str, Any]:
    """Appends the event only if the whole registry replays clean with it."""
    if opened.problems:
        raise SgvError(f"registro com problemas: {opened.problems[0]}")
    updated = reg.append(opened.document, event)
    _, problems = reg.replay(reg.parse_registry(updated), loader(folder), opened.parents)
    if problems:
        raise SgvError(problems[-1])
    write_json(folder / LOG, updated)
    return updated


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
        write_json(folder / LOG, document)
        return {"ok": True, "registry_id": registry_id, "kind": kind}, OK

    return guarded(work)


def event_record(
    kind: str, profile: Any, path: str | None, by: str, reason: str, at: str | None
) -> dict[str, Any]:
    return {
        "at": at or today(),
        "event": kind,
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": profile.sha256,
        },
        "path": path,
        "by": by,
        "reason": reason,
        "evidence": None,
    }


def register_document(
    folder: Path,
    opened: Opened,
    profile_doc: Mapping[str, Any],
    by: str,
    reason: str,
    at: str | None,
) -> dict[str, Any]:
    """Copies the document in and appends `registered`; a refusal leaves nothing behind."""
    profile = parse_sgv_profile(profile_doc)
    relative = f"profiles/{profile.profile_id}@{profile.profile_version}.json"
    target = folder / relative
    if target.exists():
        raise SgvError(f"já existe {relative}")
    write_json(target, profile_doc)
    try:
        commit_event(folder, opened, event_record("registered", profile, relative, by, reason, at))
    except SgvError:
        target.unlink()  # the copy goes with the refused event
        raise
    return {
        "ok": True,
        "registered": f"{profile.profile_id}@{profile.profile_version}",
        "sha256": profile.sha256,
    }


def register_file(
    folder: Path,
    profile_path: Path,
    by: str,
    reason: str,
    at: str | None = None,
    official: Path | None = None,
) -> Report:
    def work() -> Report:
        opened = open_registry(folder, official)
        return register_document(
            folder, opened, read_json(profile_path, "perfil"), by, reason, at
        ), OK

    return guarded(work)


def retire_file(
    folder: Path,
    ref: str,
    by: str,
    reason: str,
    at: str | None = None,
    official: Path | None = None,
) -> Report:
    def work() -> Report:
        opened = open_registry(folder, official)
        entry = find_entry(opened.entries, ref)
        commit_event(folder, opened, event_record("retired", entry.profile, None, by, reason, at))
        return {"ok": True, "retired": ref}, OK

    return guarded(work)


def list_file(folder: Path, official: Path | None = None) -> Report:
    def work() -> Report:
        opened = open_registry(folder, official)
        report = {
            "ok": not opened.problems,
            "registry_id": opened.registry.registry_id,
            "kind": opened.registry.kind,
            "events": len(opened.registry.events),
            "profiles": [_row(e, opened.parents) for e in opened.entries.values()],
            "problems": opened.problems,
        }
        return report, OK if not opened.problems else PROBLEMS

    return guarded(work)


def show_file(folder: Path, ref: str, official: Path | None = None) -> Report:
    def work() -> Report:
        opened = open_registry(folder, official)
        entry = find_entry(opened.entries, ref)
        history = [
            {"seq": e.seq, "at": e.at, "event": e.event, "by": e.by, "reason": e.reason}
            for e in entry.history
        ]
        report = {
            "ok": not opened.problems,
            **_row(entry, opened.parents),
            "history": history,
            "document": loader(folder)(entry.path),
            "problems": opened.problems,
        }
        return report, OK if not opened.problems else PROBLEMS

    return guarded(work)
