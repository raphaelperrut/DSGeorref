"""Lifecycle of the profiles in a registry, replayed from its log (EPIC-025 Lote 2).

Official registry: `registered` makes a candidate; `promoted` makes it official (only a
calibrated, non-provisional profile, with the evidence that its calibration report is the
one the profile names, and a gate decision); promoting a version retires the official
version of the same id it supersedes; `retired` ends a candidate or an official profile.
Custom registry: `registered` makes an active clone; `retired` ends it. Every clone is
checked, on every replay, against its parent in the official registry: the parent must be
there and `clone_violations` must be empty (EPIC-025 Lote 3); without the official
registry a custom one is not checked at all, so it is not used. Nothing comes back
from retired.

Every registered document is read again and checked against its event: the SHA-256, id
and version must be the event's, the file name `profiles/<id>@<version>.json`, the origin
the registry's kind, and an official profile's parent an earlier entry. `replay` returns
the entries and every problem found; a registry with problems is not used.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ..sgv import SgvError, SgvProfile, clone_violations, parse_sgv_profile
from .log import Event, Ref, Registry

CANDIDATE, OFFICIAL, RETIRED, ACTIVE = "candidate", "official", "retired", "active"
Loader = Callable[[str], Any]  # registry-relative path -> profile document


@dataclass
class Entry:
    ref: Ref
    path: str
    state: str
    profile: SgvProfile
    history: list[Event] = field(default_factory=list)


def _parent_of_clone(profile: SgvProfile, parents: Mapping[Ref, Entry] | None) -> None:
    """A clone is checked against its parent in the official registry, every time."""
    if parents is None:
        raise SgvError("um registro custom só se confere junto com o registro oficial")
    parent = parents.get(profile.lineage.parent or ("", "", ""))
    if parent is None:
        raise SgvError(
            f"{profile.profile_id}@{profile.profile_version}: o pai não está no registro oficial"
        )
    if violations := clone_violations(profile, parent.profile):
        raise SgvError(f"{profile.profile_id}@{profile.profile_version}: " + "; ".join(violations))


def _registered(
    event: Event,
    kind: str,
    entries: Mapping[Ref, Entry],
    load: Loader,
    parents: Mapping[Ref, Entry] | None,
) -> Entry:
    profile_id, version, _ = event.profile
    if any(r[:2] == (profile_id, version) for r in entries):
        raise SgvError(f"{profile_id}@{version} já registrado")
    if event.path != f"profiles/{profile_id}@{version}.json":
        raise SgvError(f"{profile_id}@{version}: path não segue profiles/<id>@<versão>.json")
    profile = parse_sgv_profile(load(event.path))
    if (profile.profile_id, profile.profile_version, profile.sha256) != event.profile:
        raise SgvError(f"{profile_id}@{version}: o documento não é o do evento (SHA-256)")
    if profile.lineage.origin != kind:
        raise SgvError(
            f"{profile_id}@{version}: perfil {profile.lineage.origin} num registro {kind}"
        )
    parent = profile.lineage.parent
    if kind == "official" and parent is not None and parent not in entries:
        raise SgvError(f"{profile_id}@{version}: o perfil pai não está neste registro")
    if kind == "custom":
        _parent_of_clone(profile, parents)
    state = CANDIDATE if kind == "official" else ACTIVE
    return Entry(event.profile, event.path, state, profile, [event])


def _promoted(event: Event, entries: dict[Ref, Entry]) -> None:
    entry = entries[event.profile]
    calibration = entry.profile.calibration
    if entry.state != CANDIDATE:
        raise SgvError(f"{event.profile[0]}@{event.profile[1]}: só um candidato é promovido")
    if entry.profile.provisional or calibration is None:
        raise SgvError(f"{event.profile[0]}@{event.profile[1]}: perfil provisório não é promovido")
    if (event.evidence or {}).get("calibration_report_sha256") != calibration.report_sha256:
        raise SgvError(f"{event.profile[0]}@{event.profile[1]}: o relatório não é o da calibração")
    for other in entries.values():
        if other.ref[0] == event.profile[0] and other.state == OFFICIAL:
            other.state = RETIRED  # superseded by the new official version
            other.history.append(event)
    entry.state = OFFICIAL


def _apply(
    event: Event,
    kind: str,
    entries: dict[Ref, Entry],
    load: Loader,
    parents: Mapping[Ref, Entry] | None,
) -> None:
    if event.event == "registered":
        entries[event.profile] = _registered(event, kind, entries, load, parents)
        return
    if event.profile not in entries:
        raise SgvError(f"{event.profile[0]}@{event.profile[1]}: perfil não registrado")
    if event.event == "promoted":
        _promoted(event, entries)
    elif entries[event.profile].state == RETIRED:
        raise SgvError(f"{event.profile[0]}@{event.profile[1]}: já aposentado")
    else:
        entries[event.profile].state = RETIRED
    entries[event.profile].history.append(event)


def replay(
    registry: Registry, load: Loader, parents: Mapping[Ref, Entry] | None = None
) -> tuple[dict[Ref, Entry], list[str]]:
    """`parents`: the official registry's entries, required to check a custom registry."""
    entries: dict[Ref, Entry] = {}
    problems = []
    for event in registry.events:
        try:
            _apply(event, registry.kind, entries, load, parents)
        except (OSError, ValueError) as error:  # SgvError is a ValueError
            problems.append(f"evento {event.seq}: {error}")
    return entries, problems
