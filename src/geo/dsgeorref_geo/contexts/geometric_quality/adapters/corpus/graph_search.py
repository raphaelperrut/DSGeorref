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
"""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

from .bootstrap_attempt import Photo, Settings, attempt, footprint, overlaps
from .checking import load

COMPONENTS = "provisional-components.json"
MOSAIC_MEMBERS = 4  # neighbours in one mosaic attempt, at most
Pair = frozenset[str]


@dataclass(frozen=True)
class Hints:
    """What the provisional components say of the nodes (pair ids): the score of each
    linked pair and the companions of each photo (the other photos of its component)."""

    scores: Mapping[Pair, float] = field(default_factory=dict)
    together: Mapping[str, frozenset[str]] = field(default_factory=dict)


def hints(path: Path | None, photos: Mapping[str, Photo], assets: set[str]) -> Hints:
    """The provisional components (a file, or the folder that holds one) as hints. Their
    photos must be photos of the corpus; nodes are matched by their target asset."""
    if path is None:
        return Hints()
    file = path / COMPONENTS if path.is_dir() else path
    found = pc.parse_components(load(file, "componentes provisórios"))
    if unknown := sorted({p.asset_id for p in found.photos} - assets):
        raise pc.ComponentsError(f"componentes de outro corpus: {', '.join(unknown[:3])}")
    by_asset: dict[str, list[str]] = {}
    for pair_id, photo in sorted(photos.items()):
        by_asset.setdefault(photo.asset_id, []).append(pair_id)
    scores = {
        frozenset((a, b)): found.profile.score(link)
        for link in found.links
        for a in by_asset.get(link.a, ())
        for b in by_asset.get(link.b, ())
    }
    together: dict[str, frozenset[str]] = {}
    for group in found.components:
        members = frozenset(n for asset in group.nodes for n in by_asset.get(asset, ()))
        for member in members:
            together[member] = members - {member}
    return Hints(scores, together)


def gather(dependent: str, photos: Mapping[str, Photo], hints_: Hints) -> dict[str, g.Candidate]:
    """The candidates of one dependent, all compatible so far (`tried` stands for that
    until the waves decide), keyed by node."""
    own = footprint(photos[dependent].candidate)
    found = {}
    for other in sorted(photos):
        if photos[other].asset_id == photos[dependent].asset_id:
            continue  # the photo itself (or another pair of the same photo)
        theirs = footprint(photos[other].candidate)
        share = None
        if own is not None and theirs is not None and own[0] == theirs[0]:
            share = round(overlaps(own[1], theirs[1]), 4) or None
        sources = ("overlap",) * (share is not None)
        sources += ("provisional",) * (other in hints_.together.get(dependent, ()))
        if sources:
            score = hints_.scores.get(frozenset((dependent, other)))
            found[other] = g.Candidate(other, sources, score, share, "tried")
            if own is not None and theirs is not None and own[0] != theirs[0]:
                found[other] = replace(found[other], state="incompatible", reason="other_crs")
    return found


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
    search.tried[dependent.pair_id] = search.tried.get(dependent.pair_id, 0) + 1
    search.used += 1
    return replace(edge, hop=hop)


def _mosaic(
    search: Search, dependent: Photo, usable: Sequence[g.Candidate], references: Mapping[str, Photo]
) -> list[g.Candidate]:
    """The neighbours of a mosaic attempt (ADR-065, D4): with the profile's `mosaic`, the
    first usable ones in rank order, up to MOSAIC_MEMBERS, in the first one's CRS; none
    when fewer than two, or when the budget leaves no attempt."""
    if not search.profile.mosaic or search.budget(dependent.pair_id) is not None:
        return []
    crs = [footprint(references[c.node].candidate) for c in usable]
    first = next((area[0] for area in crs if area is not None), None)
    members = [
        c for c, area in zip(usable, crs, strict=True) if area is not None and area[0] == first
    ][:MOSAIC_MEMBERS]
    return members if len(members) >= 2 else []


def _turn(
    search: Search, dependent: Photo, references: Mapping[str, Photo], wave: tuple[Settings, int]
) -> list[g.Edge]:
    """One dependent's turn in a wave: with the profile's `mosaic`, first one attempt with
    its usable neighbours together; if that is not verified, each usable candidate alone,
    in rank order, while the budget lasts (a neighbour of the mosaic stays `tried` when
    the budget leaves no attempt of its own)."""
    pending = search.pending[dependent.pair_id]
    usable = g.ranked(
        c for c in pending.values() if c.node in references and c.state != "incompatible"
    )
    members = _mosaic(search, dependent, usable, references)
    mine = []
    if members:
        edge = _try(search, dependent, [references[c.node] for c in members], wave)
        for candidate in members:
            search.decide(dependent.pair_id, candidate)
        mine += [] if edge is None else [edge]
        if edge is not None and edge.verified:
            return mine
    joined = {c.node for c in members}
    return mine + _alone(search, dependent, (usable, joined), references, wave)


def _alone(
    search: Search,
    dependent: Photo,
    usable: tuple[Sequence[g.Candidate], set[str]],
    references: Mapping[str, Photo],
    wave: tuple[Settings, int],
) -> list[g.Edge]:
    """Each usable candidate alone, in rank order, while the budget lasts; one already in
    a mosaic attempt (`joined`) is tried whatever happens here."""
    candidates, joined = usable
    mine = []
    for candidate in candidates:
        spent = search.budget(dependent.pair_id)
        if spent is not None:
            if candidate.node not in joined:
                found = replace(candidate, state="not_examined", reason=spent)
                search.decide(dependent.pair_id, found)
            continue
        edge = _try(search, dependent, [references[candidate.node]], wave)
        if candidate.node not in joined:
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
            return replace(photo, candidate=load(path, "candidato da tentativa"), support=True)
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


def widened(
    previous: Mapping[str, Sequence[g.Candidate]], kept: Sequence[g.Edge], profile: g.GraphProfile
) -> Search:
    """The start of a widened retry (`--widen`, ADR-065, D6): the dependents whose earlier
    search left candidates `not_examined` take them up again, with what they already
    tried counted against the (larger) budget; the rest of their search stands."""
    pending: dict[str, dict[str, g.Candidate]] = {}
    decided: dict[str, dict[str, g.Candidate]] = {}
    for dependent, candidates in sorted(previous.items()):
        pending[dependent] = {
            c.node: replace(c, state="tried", reason=None)
            for c in candidates
            if c.state == "not_examined"
        }
        decided[dependent] = {c.node: c for c in candidates if c.state != "not_examined"}
    intra = [e for e in kept if e.kind == "intra"]
    tried = {d: sum(e.source == d for e in intra) for d in pending}
    return Search(profile, pending, len(intra), decided, tried=tried)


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
    _wave(state, photos, {s: photos[s] for s in seeds}, (run, 1))
    if profile.max_depth == 2:
        chosen = [e for e in (*kept[0], *state.edges) if e.kind == "intra" and e.hop == 1]
        found = (
            (e.source, _recovered_photo(photos[e.source], e, (run.out, *kept[1])))
            for e in chosen
            if e.chosen and e.verified
        )
        recovered = {node: photo for node, photo in found if photo is not None}
        _second(state, photos, recovered)
        _wave(state, photos, recovered, (run, 2))
    attempted = {e.source for e in (*kept[0], *state.edges) if e.kind == "intra"}
    return _found(state, photos, sorted(state.pending), attempted)


def _found(
    state: Search, photos: Mapping[str, Photo], dependents: Sequence[str], attempted: set[str]
) -> Found:
    resolved = _resolved(state.edges)
    searches, diagnostics = {}, {}
    for dependent in dependents:
        why = "already_resolved" if dependent in resolved else "not_a_reference"
        for candidate in list(state.pending[dependent].values()):
            if candidate.state != "incompatible":
                candidate = replace(candidate, state="incompatible", reason=why)
            state.decide(dependent, candidate)
        mine = tuple(sorted(state.decided.get(dependent, {}).values(), key=lambda c: c.node))
        searches[dependent] = mine
        if dependent not in attempted and not any(c.state == "not_examined" for c in mine):
            own = footprint(photos[dependent].candidate)
            diagnostics[dependent] = (
                "no_candidate" if own is None and not mine else "no_seed_neighbour"
            )
    return Found(state.edges, searches, diagnostics, state.problems, state.waves)
