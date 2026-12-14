"""The `provisional-components` 1.0.0 document (D5): made by `components_document`, read
back by `parse_components`, which fails closed when it does not hold together: a link or a
correction naming an unknown photo, a repeated pair, or a score, a join or components that
are not what the profile and the corrections give. It always says `provisional: true` and
holds no edges, seeds or verdicts: it is a hint for the neighbour search, never proof."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .errors import ComponentsError
from .grouping import Group, group, joined
from .model import Clue, Correction, Link, Photo
from .profile import ComponentsProfile

COMPONENTS_VERSION = "1.0.0"
KEYS = {
    "schema_version",
    "components_id",
    "created_at",
    "provisional",
    "input",
    "previous",
    "profile",
    "photos",
    "links",
    "corrections",
    "budget",
    "components",
}


@dataclass(frozen=True)
class ProvisionalComponents:
    components_id: str
    profile: ComponentsProfile
    photos: tuple[Photo, ...]
    links: tuple[Link, ...]
    corrections: tuple[Correction, ...]
    components: tuple[Group, ...]


def _check(photos: Sequence[Photo], links: Sequence[Link], fixes: Sequence[Correction]) -> None:
    known = {p.node_id for p in photos}
    if len(known) != len(photos):
        raise ComponentsError("componentes: foto repetida")
    pairs = [link.pair for link in links]
    if len(set(pairs)) != len(pairs) or any(not p <= known for p in pairs):
        raise ComponentsError("componentes: par repetido ou com foto desconhecida")
    for fix in fixes:
        if not {*fix.nodes, *([fix.to] if fix.to else [])} <= known:
            raise ComponentsError(f"correção {fix.kind}: foto desconhecida")


def components_document(
    head: Mapping[str, Any],
    profile: ComponentsProfile,
    photos: Sequence[Photo],
    links: Sequence[Link],
    corrections: Sequence[Correction],
) -> dict[str, Any]:
    """`head`: components_id, created_at, input, previous, profile_sha256 and budget."""
    _check(photos, links, corrections)
    found = group(photos, joined(profile, links, corrections))
    return {
        "schema_version": COMPONENTS_VERSION,
        **{k: head[k] for k in ("components_id", "created_at", "input", "previous")},
        "provisional": True,
        "profile": {
            "profile_id": profile.profile_id,
            "profile_version": profile.profile_version,
            "sha256": head["profile_sha256"],
            "weights": dict(profile.weights),
            "threshold": profile.threshold,
        },
        "photos": [dict(p.__dict__) for p in photos],
        "links": [_link_document(profile, link) for link in links],
        "corrections": [{**c.__dict__, "nodes": list(c.nodes)} for c in corrections],
        "budget": dict(head["budget"]),
        "components": [{"component_id": g.component_id, "nodes": list(g.nodes)} for g in found],
    }


def _link_document(profile: ComponentsProfile, link: Link) -> dict[str, Any]:
    return {
        "a": link.a,
        "b": link.b,
        "clues": [dict(c.__dict__) for c in link.clues],
        "score": profile.score(link),
        "joins": profile.joins(link),
    }


def _read(document: Mapping[str, Any]) -> ProvisionalComponents:
    raw = document["profile"]
    profile = ComponentsProfile(
        str(raw["profile_id"]),
        str(raw["profile_version"]),
        tuple((str(k), float(v)) for k, v in raw["weights"].items()),
        float(raw["threshold"]),
    )
    photos = tuple(
        Photo(str(p["node_id"]), str(p["asset_id"]), str(p["name"])) for p in document["photos"]
    )
    links = tuple(
        Link(str(k["a"]), str(k["b"]), tuple(Clue(**c) for c in k["clues"]))
        for k in document["links"]
    )
    fixes = tuple(
        Correction(c["kind"], tuple(c["nodes"]), c["to"], c["by"], c["at"], c["reason"])
        for c in document["corrections"]
    )
    return ProvisionalComponents(str(document["components_id"]), profile, photos, links, fixes, ())


def parse_components(document: Mapping[str, Any]) -> ProvisionalComponents:
    if set(document) != KEYS or document["schema_version"] != COMPONENTS_VERSION:
        raise ComponentsError("componentes: campos ou versão inesperados")
    if document["provisional"] is not True:
        raise ComponentsError("componentes: o documento é sempre provisório")
    try:
        read = _read(document)
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        if isinstance(error, ComponentsError):
            raise
        raise ComponentsError(f"componentes malformados: {error}") from error
    _check(read.photos, read.links, read.corrections)
    profile = read.profile
    stored = [(k["score"], k["joins"]) for k in document["links"]]
    if stored != [(profile.score(k), profile.joins(k)) for k in read.links]:
        raise ComponentsError("componentes: score ou junção não conferem com o perfil")
    found = group(read.photos, joined(profile, read.links, read.corrections))
    made = [{"component_id": g.component_id, "nodes": list(g.nodes)} for g in found]
    if document["components"] != made:
        raise ComponentsError("componentes: não conferem com as ligações e correções")
    return ProvisionalComponents(
        read.components_id, profile, read.photos, read.links, read.corrections, found
    )
