"""What a new attempt of `ops reference-graph` keeps of an earlier graph (EPIC-053 Lote 3,
ADR-063; EPIC-055 Lotes 2 and 3, ADR-065).

- `--previous DIR` alone: a full new attempt; it carries the approvals and the search's
  profile, nothing else.
- `--previous DIR --component ID`: only that component is tried again; the rest is kept,
  refreshed (invalidated where its inputs changed, or where its seed is no seed any
  more), with the searches and diagnostics of the photos outside it; same profile.
- `--previous DIR --photos ID...` (EPIC-057 Lote 3, ADR-067 D5): only those photos are
  tried again, none of them usable in the earlier graph (a seed or a recovered photo is
  never redone); the rest is kept as with `--component`. The profile may grow (more hops,
  the mosaic, more budget), never shrink, so what is kept still fits it.
- `--previous DIR --widen` (D6): only the unresolved photos whose search left candidates
  `not_examined` take them up again, with a larger budget; everything else is kept as
  above. Never automatic: the cost is asked for.

The attempts a new graph keeps are copied beside it (`tentativas/`), so its folder holds
every file its edges name.
"""

import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g

from ...domain import corpus
from .graph_maintenance import refreshed
from .graph_search import Search

Searches = dict[str, tuple[g.Candidate, ...]]


@dataclass(frozen=True)
class Retry:
    only: set[str] | None = None  # the photos to search again (None: every dependent)
    kept: list[g.Edge] = field(default_factory=list)
    told: dict[str, str] = field(default_factory=dict)  # diagnostics kept
    searches: Searches = field(default_factory=dict)  # searches kept
    widen: Searches | None = None  # --widen: the searches taken up again


def graph_profile(options: Mapping[str, Any], previous: Any) -> g.GraphProfile:
    """The search's profile (ADR-065): the defaults, or a retry's previous graph's, with
    what the options say over them. The mosaic and the second hop come together or not at
    all (the AST-10 benchmark: neither gained alone). A retry of one component keeps the
    previous profile; a widened one must have a larger budget and drop no hop nor the
    mosaic."""
    base = g.GraphProfile() if previous is None else previous[0].profile
    wanted = {
        "max_depth": options.get("max_depth"),
        "attempts_per_photo": options.get("attempts_per_photo"),
        "attempts_total": options.get("attempts_total"),
        "mosaic": options.get("mosaic"),
    }
    profile = replace(base, **{k: v for k, v in wanted.items() if v is not None})
    if profile.mosaic != (profile.max_depth == 2):  # decision of the Owner, 15/12/2026
        raise corpus.CorpusError("--mosaic e --max-depth 2 só andam juntos")
    if previous is None:
        return profile
    if options.get("component") is not None and profile != base:
        raise corpus.CorpusError("--component usa o perfil de busca do grafo anterior")
    if options.get("photos") and not _not_narrower(profile, base):
        raise corpus.CorpusError(
            "--photos não reduz o perfil do grafo anterior (saltos, mosaico, orçamento)"
        )
    if options.get("widen") and not _wider(profile, base):
        raise corpus.CorpusError(
            "--widen exige mais orçamento (--attempts-per-photo ou --attempts-total maior), "
            "sem reduzir --max-depth nem tirar o --mosaic"
        )
    return profile


def _not_narrower(new: g.GraphProfile, old: g.GraphProfile) -> bool:
    total = old.attempts_total is None or (
        new.attempts_total is None or new.attempts_total >= old.attempts_total
    )
    return (
        new.max_depth >= old.max_depth
        and (new.mosaic or not old.mosaic)
        and new.attempts_per_photo >= old.attempts_per_photo
        and total
    )


def _wider(new: g.GraphProfile, old: g.GraphProfile) -> bool:
    if new.max_depth < old.max_depth or (old.mosaic and not new.mosaic):
        return False
    per_photo = new.attempts_per_photo > old.attempts_per_photo
    total = old.attempts_total is not None and (
        new.attempts_total is None or new.attempts_total > old.attempts_total
    )
    return per_photo or total


def retry(
    previous: Any, options: Mapping[str, Any], nodes: Sequence[g.Node], folders: tuple[Path, Path]
) -> Retry:
    """What the new graph keeps of `previous` (load_graph's), by the options."""
    component, widen = options.get("component"), bool(options.get("widen"))
    photos = tuple(options.get("photos") or ())
    if previous is None:
        if component is not None or widen or photos:
            raise corpus.CorpusError("--component, --photos e --widen exigem --previous")
        return Retry()
    if sum((component is not None, widen, bool(photos))) > 1:
        raise corpus.CorpusError("--component, --photos e --widen não andam juntos")
    graph, earlier = previous[0], Path(options["previous"])
    if widen:
        return _widen(graph, nodes, (*folders, earlier))
    if photos:
        return _photos(graph, set(photos), nodes, (*folders, earlier))
    if component is None:
        return Retry()  # a full new attempt, carrying the approvals
    members = next((c.nodes for c in graph.components if c.component_id == component), None)
    if members is None:
        raise corpus.CorpusError(f"componente fora do grafo anterior: {component}")
    kept = [e for e in _kept(graph, nodes, (*folders, earlier)) if e.source not in members]
    return Retry(set(members), kept, *_outside(graph, set(members)))


def _photos(
    graph: g.ReferenceGraph,
    photos: set[str],
    nodes: Sequence[g.Node],
    folders: tuple[Path, Path, Path],
) -> Retry:
    """`--photos` (ADR-067 D5): only these photos again, none of them usable before."""
    if unknown := sorted(photos - {n.node_id for n in graph.nodes}):
        raise corpus.CorpusError(f"--photos fora do grafo anterior: {', '.join(unknown)}")
    kept = _kept(graph, nodes, folders)
    resolution = _resolution(graph, kept, folders)
    seeds = {n.node_id for n in nodes if n.may_seed()}
    if usable := sorted(p for p in photos if p in seeds or resolution[p]["status"] != "unresolved"):
        raise corpus.CorpusError(f"--photos não refaz foto utilizável: {', '.join(usable)}")
    return Retry(photos, [e for e in kept if e.source not in photos], *_outside(graph, photos))


def _kept(
    graph: g.ReferenceGraph, nodes: Sequence[g.Node], folders: tuple[Path, Path, Path]
) -> list[g.Edge]:
    """The earlier graph's intra edges, refreshed and audited in its folder (the third,
    EPIC-056); one whose seed is no seed any more is invalidated."""
    seeds = {n.node_id for n in nodes if n.may_seed()}
    edges, _ = refreshed(graph, folders[:2], audited=folders[2])
    kept = []
    for edge in edges:
        if edge.kind != "intra":
            continue
        if edge.verified and edge.hop == 1 and not set(edge.leans_on) <= seeds:
            edge = replace(edge, state="invalidated", reason=f"seed_lost:{edge.target}")
        kept.append(edge)
    return kept


def _resolution(
    graph: g.ReferenceGraph, kept: Sequence[g.Edge], folders: tuple[Path, Path, Path]
) -> dict[str, dict[str, str | None]]:
    """The earlier graph's resolution as it stands now: its seed edges, refreshed, and the
    intra edges kept (without the seed edges nothing would count as resolved)."""
    edges, _ = refreshed(graph, folders[:2], audited=folders[2])
    seeds = [e for e in edges if e.kind != "intra"]
    return g.resolve(graph.nodes, [*seeds, *kept], graph.diagnostics, graph.searches)


def _outside(graph: g.ReferenceGraph, members: set[str]) -> tuple[dict[str, str], Searches]:
    """The diagnostics and searches a retry keeps: those of the other photos."""
    told = {k: v for k, v in graph.diagnostics.items() if k not in members}
    return told, {k: v for k, v in graph.searches.items() if k not in members}


def _widen(
    graph: g.ReferenceGraph, nodes: Sequence[g.Node], folders: tuple[Path, Path, Path]
) -> Retry:
    kept = _kept(graph, nodes, folders)
    resolution = _resolution(graph, kept, folders)
    seeds = {n.node_id for n in nodes if n.may_seed()}
    again = {
        d: cs
        for d, cs in graph.searches.items()
        if d not in seeds
        and resolution.get(d, {}).get("status") == "unresolved"
        and any(c.state == "not_examined" for c in cs)
    }
    if not again:
        raise corpus.CorpusError("--widen: nenhuma foto sem resultado com candidata não examinada")
    return Retry(set(again), kept, *_outside(graph, set(again)), widen=again)


def carry(kept: Sequence[g.Edge], earlier: Path, out: Path) -> None:
    """The files of the attempts a new graph keeps, copied from the earlier graph's
    folder into the new one (never over a file already there)."""
    folder = out / "tentativas"
    for edge in kept:
        for suffix in (".json", ".gcps.json", ".verdict.json", ".camera.json"):
            source = earlier / "tentativas" / f"{edge.edge_id}{suffix}"
            target = folder / source.name
            if source.is_file() and not target.exists():
                folder.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)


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
