"""The candidates of a dependent in `ops reference-graph` (EPIC-055 Lote 2, ADR-065, D1):
the photos whose probable area overlaps its own (any photo, seed or not) and, with
`--components`, the photos the provisional components (EPIC-054) put beside it, scored by
their link. A photo with no candidate of its own is found through the latter only."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from dsgeorref_geo.contexts.reference_discovery.domain import graph as g
from dsgeorref_geo.contexts.reference_discovery.domain import provisional as pc

from .bootstrap_attempt import Photo, footprint, overlaps
from .checking import load

COMPONENTS = "provisional-components.json"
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
