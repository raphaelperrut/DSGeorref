"""The budgeted neighbour search of `ops reference-graph` (EPIC-055 Lote 2, ADR-065,
REQ-DIS-002, REQ-MOS-002).

The candidates of a dependent are gathered once: the photos whose probable area overlaps
its own (any photo, seed or not) and, with `--components`, the photos the provisional
components (EPIC-054) put beside it, scored by their link. A photo with no candidate of its
own is tried through the latter; its attempt's window is the neighbour's area.

The search goes in waves. Wave 1 tries the dependents against the seeds among their
candidates; with `max_depth` 2, wave 2 tries the ones still unresolved against the photos
recovered at wave 1 (their reference is rendered from the attempt that recovered them, and
a recovered photo's area may add a candidate). In each wave a dependent takes its usable
candidates in rank order (provisional score, overlap, name) while the budget lasts: per
photo, across both waves, and in all. What the budget left is `not_examined`, with which
budget ran out; what can never be tried is `incompatible`, with why. Every attempt still
needs the dependent's own SGV (bootstrap_attempt.py); the search only chooses what to try.

The mosaic (`--mosaic`) is the last resort, by decision of the Owner (EPIC-055 Lote 4):
after the waves, a dependent no attempt alone recovered tries one mosaic of its neighbours
(seeds and photos recovered at hop 1), outside the budget per photo and within the total.
The order of the whole chain is: the photo against the external reference (the run),
then each neighbour alone, then the georeferenced mosaic of the neighbours, which brings
the most distortion.
"""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from .bootstrap_attempt import Photo, Settings, attempt, footprint, overlaps
from .checking import load
from .graph_candidates import Hints, gather

MOSAIC_MEMBERS = 4  # neighbours in one mosaic attempt, at most


@dataclass
class Search:
    """The state of one search: what is still pending, what was decided, the edges made,
    the attempts per dependent and in all, what could not be attempted, and each wave's
    telemetry."""

    profile: g.GraphProfile
    pending: dict[str, dict[str, g.Candidate]]
    used: int = 0  # attempts in all, the kept ones of a retry included
    decided: dict[str, dict[str, g.Candidate]] = field(default_factory=dict)
    edges: list[g.Edge] = field(default_factory=list)
    tried: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    waves: list[dict[str, Any]] = field(default_factory=list)
    mosaics: set[str] = field(default_factory=set)  # dependents a kept mosaic already tried
    excluded: dict[str, str] = field(default_factory=dict)  # no reference, and why (Owner)

    def decide(self, dependent: str, candidate: g.Candidate) -> None:
        self.pending[dependent].pop(candidate.node, None)
        self.decided.setdefault(dependent, {})[candidate.node] = candidate

    def budget(self, dependent: str) -> str | None:
        """Which budget stops the next attempt of `dependent`, if any."""
        if self.tried.get(dependent, 0) >= self.profile.attempts_per_photo:
            return "budget_photo"
        total = self.profile.attempts_total
        return "budget_total" if total is not None and self.used >= total else None


def _try(
    search: Search, dependent: Photo, references: Sequence[Photo], wave: tuple[Settings, int]
) -> g.Edge | None:
    settings, hop = wave
    try:
        edge = attempt(dependent, references, settings)
    except (OSError, ValueError) as error:  # GeoreferencingError and SgvError too
        names = "+".join(r.pair_id for r in references)
        search.problems.append(f"{dependent.pair_id} por {names}: {error}")
        return None
    if len(references) == 1:  # the budget per photo counts the attempts alone
        search.tried[dependent.pair_id] = search.tried.get(dependent.pair_id, 0) + 1
    search.used += 1
    return replace(edge, hop=hop)


def _turn(
    search: Search, dependent: Photo, references: Mapping[str, Photo], wave: tuple[Settings, int]
) -> list[g.Edge]:
    """One dependent's turn in a wave: each usable candidate alone, in rank order, while
    the budget lasts."""
    pending = search.pending[dependent.pair_id]
    usable = g.ranked(
        c for c in pending.values() if c.node in references and c.state != "incompatible"
    )
    return _alone(search, dependent, usable, references, wave)


def _members(search: Search, dependent: str, references: Mapping[str, Photo]) -> list[g.Candidate]:
    """The neighbours of a dependent's mosaic (ADR-065, D4 as amended in Lote 4): its
    candidates that are references (tried alone or left by the budget), in rank order,
    up to MOSAIC_MEMBERS, in the first one's CRS; none when fewer than two."""
    known = {**search.pending[dependent], **search.decided.get(dependent, {})}
    usable = g.ranked(
        c
        for c in known.values()
        if c.node in references and c.state != "incompatible" and c.reason != "attempt_failed"
    )
    areas = [footprint(references[c.node].candidate) for c in usable]
    first = next((area[0] for area in areas if area is not None), None)
    members = [
        c for c, area in zip(usable, areas, strict=True) if area is not None and area[0] == first
    ][:MOSAIC_MEMBERS]
    return members if len(members) >= 2 else []


def _rescue(
    search: Search,
    photos: Mapping[str, Photo],
    references: tuple[set[str], Mapping[str, Photo]],
    run: Settings,
) -> None:
    """The last resort (decision of the Owner, EPIC-055 Lote 4): a dependent no attempt
    alone recovered tries one mosaic of its neighbours, the seeds and the photos recovered
    at hop 1 among its candidates, if the run's total budget allows (the budget per photo
    counts attempts alone). Its neighbours become `tried`."""
    seeds, usable = references
    start, before, recovered = time.monotonic(), search.used, 0
    resolved = _resolved(search.edges)
    waiting = [d for d in sorted(search.pending) if d not in resolved | search.mosaics]
    for dependent in waiting:
        members = _members(search, dependent, usable)
        total = search.profile.attempts_total
        if not members or (total is not None and search.used >= total):
            continue
        hop = 1 if {c.node for c in members} <= seeds else 2
        edge = _try(search, photos[dependent], [usable[c.node] for c in members], (run, hop))
        if edge is None:
            continue  # the problem is listed; the neighbours keep what they were
        for candidate in members:
            search.decide(dependent, replace(candidate, state="tried", reason=None))
        search.edges.append(replace(edge, chosen=edge.verified))
        recovered += edge.verified
    search.waves.append(
        {
            "hop": None,
            "stage": "mosaic",
            "dependents": len(waiting),
            "references": len(usable),
            "attempts": search.used - before,
            "recovered": recovered,
            "seconds": round(time.monotonic() - start, 1),
        }
    )


def _alone(
    search: Search,
    dependent: Photo,
    usable: Sequence[g.Candidate],
    references: Mapping[str, Photo],
    wave: tuple[Settings, int],
) -> list[g.Edge]:
    """Each usable candidate alone, in rank order, while the budget lasts."""
    mine = []
    for candidate in usable:
        spent = search.budget(dependent.pair_id)
        if spent is not None:
            found = replace(candidate, state="not_examined", reason=spent)
            search.decide(dependent.pair_id, found)
            continue
        edge = _try(search, dependent, [references[candidate.node]], wave)
        failed = replace(candidate, state="incompatible", reason="attempt_failed")
        search.decide(dependent.pair_id, candidate if edge is not None else failed)
        mine += [] if edge is None else [edge]
    return mine


def _wave(
    search: Search,
    photos: Mapping[str, Photo],
    references: Mapping[str, Photo],
    wave: tuple[Settings, int],
) -> set[str]:
    """One wave over the dependents still pending: the ones it recovered."""
    start, before, recovered = time.monotonic(), search.used, set()
    examined = [d for d in sorted(search.pending) if d not in _resolved(search.edges)]
    for dependent in examined:
        mine = _turn(search, photos[dependent], references, wave)
        best = g.choose(mine)
        search.edges += [e if e is not best else replace(e, chosen=True) for e in mine]
        if best is not None:
            recovered.add(dependent)
    search.waves.append(
        {
            "hop": wave[1],
            "dependents": len(examined),
            "references": len(references),
            "attempts": search.used - before,
            "recovered": len(recovered),
            "seconds": round(time.monotonic() - start, 1),
        }
    )
    return recovered


def _resolved(edges: Sequence[g.Edge]) -> set[str]:
    return {e.source for e in edges if e.kind == "intra" and e.chosen and e.verified}


def _recovered_photo(photo: Photo, edge: g.Edge, folders: Sequence[Path]) -> Photo | None:
    """A photo recovered at hop 1, as a reference: its candidate is the attempt's."""
    for folder in folders:
        path = folder / "tentativas" / f"{edge.edge_id}.json"
        if path.is_file():
            candidate = load(path, "candidato da tentativa")
            return replace(
                photo, candidate=candidate, support=True, pose=(path.parent, edge.edge_id)
            )
    return None


def _second(search: Search, photos: Mapping[str, Photo], recovered: Mapping[str, Photo]) -> None:
    """Before wave 2: a photo recovered at hop 1 whose new area overlaps a pending
    dependent becomes its candidate, if it was not one already."""
    for dependent, pending in search.pending.items():
        own = footprint(photos[dependent].candidate)
        known = {*pending, *search.decided.get(dependent, {})}
        for node, photo in sorted(recovered.items()):
            area = footprint(photo.candidate)
            if own is None or area is None or node in known or own[0] != area[0]:
                continue
            if photo.asset_id != photos[dependent].asset_id and (
                share := overlaps(own[1], area[1])
            ):
                found = g.Candidate(node, ("overlap",), None, round(share, 4), "tried")
                pending[node] = found


@dataclass(frozen=True)
class Found:
    edges: list[g.Edge]
    searches: dict[str, tuple[g.Candidate, ...]]
    diagnostics: dict[str, str]
    problems: list[str]
    waves: list[dict[str, Any]]


def search(
    photos: Mapping[str, Photo],
    seeds: Sequence[str],
    dependents: Sequence[str],
    settings: tuple[Settings, g.GraphProfile, Hints],
    kept: tuple[Sequence[g.Edge], Sequence[Path], Search | None] = ((), (), None),
) -> Found:
    """The waves over `dependents` (the photos to try now); `kept`: the intra edges a
    retry keeps (they count in the total budget, and a photo they recovered at hop 1 may
    be a reference at hop 2), the folders their attempts are in and, for a widened retry,
    where its search starts (`widened`)."""
    run, profile, hints_ = settings
    state = kept[2]
    if state is None:
        pending = {d: gather(d, photos, hints_) for d in dependents}
        state = Search(profile, pending, sum(e.kind == "intra" for e in kept[0]))
    state.mosaics |= {e.source for e in kept[0] if e.kind == "intra" and e.mosaic}
    references = _orthophotos(state, run, {s: photos[s] for s in seeds})
    _wave(state, photos, references, (run, 1))
    if profile.max_depth == 2:
        references |= _hop_two(state, photos, kept, run)
    if profile.mosaic:
        _rescue(state, photos, (set(seeds), references), run)
    attempted = {e.source for e in (*kept[0], *state.edges) if e.kind == "intra"}
    return _found(state, photos, sorted(state.pending), attempted)


def _hop_two(
    state: Search,
    photos: Mapping[str, Photo],
    kept: tuple[Sequence[g.Edge], Sequence[Path], Search | None],
    run: Settings,
) -> dict[str, Photo]:
    """Wave 2: the photos recovered at hop 1 (kept or new) as references; returns them."""
    chosen = [e for e in (*kept[0], *state.edges) if e.kind == "intra" and e.hop == 1]
    found = (
        (e.source, _recovered_photo(photos[e.source], e, (run.out, *kept[1])))
        for e in chosen
        if e.chosen and e.verified
    )
    recovered = {node: photo for node, photo in found if photo is not None}
    recovered = _orthophotos(state, run, recovered)
    _second(state, photos, recovered)
    _wave(state, photos, recovered, (run, 2))
    return recovered


def _orthophotos(
    state: Search, run: Settings | None, photos: Mapping[str, Photo]
) -> dict[str, Photo]:
    """The photos that may be references: with the project, only those the rule renders as
    an orthophoto (decision of the Owner, 15/12/2026: no recovery worse than the photo's
    own); the others are remembered with why, for their candidates."""
    if run is None or run.project is None:  # no project: tests of the search alone
        return dict(photos)
    usable = {}
    for node, photo in sorted(photos.items()):
        why = run.project.refuses(photo.pose)
        if why is None:
            usable[node] = photo
        else:
            state.excluded[node] = why
    return usable


def _found(
    state: Search, photos: Mapping[str, Photo], dependents: Sequence[str], attempted: set[str]
) -> Found:
    resolved = _resolved(state.edges)
    searches, diagnostics = {}, {}
    for dependent in dependents:
        why = "already_resolved" if dependent in resolved else "not_a_reference"
        for candidate in list(state.pending[dependent].values()):
            if candidate.state != "incompatible":
                reason = state.excluded.get(candidate.node, why)
                candidate = replace(candidate, state="incompatible", reason=reason)
            state.decide(dependent, candidate)
        mine = tuple(sorted(state.decided.get(dependent, {}).values(), key=lambda c: c.node))
        searches[dependent] = mine
        if dependent not in attempted and not any(c.state == "not_examined" for c in mine):
            own = footprint(photos[dependent].candidate)
            diagnostics[dependent] = (
                "no_candidate" if own is None and not mine else "no_seed_neighbour"
            )
    return Found(state.edges, searches, diagnostics, state.problems, state.waves)
