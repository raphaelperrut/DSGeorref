"""The lot result `lot-results` 1.0.0 (ADR-067, EPIC-057, REQ-BAT-001).

Built from the photos (model.py): each photo once, in one component; a component is
`resolved` (every photo usable), `partial` or `unresolved` (none); the lot `succeeded`,
`partially_succeeded` or `failed`, the job's words (ADR-039). Each component lists the next
steps of its photos that are not usable (steps.py), with the photos and the command. A
retry's result names the one before (`previous`) and what changed (`changes`: photos
recovered, photos lost, usable photos kept). Read back, a document must be exactly what its
photos give (fail-closed).
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .model import DIRECT, GRAPH, LotError, Photo
from .steps import ACTIONS, STEPS_VERSION, actions, command

SCHEMA_VERSION = "1.0.0"
KEYS: tuple[str, ...] = (
    *("schema_version", "lot_id", "created_at", "status", "steps_version", "sources"),
    *("summary", "components", "photos", "previous", "changes"),
)
PHOTO_KEYS: tuple[str, ...] = (
    *("image_id", "name", "relative_path", "attempt", "component_id", "usable", "origin"),
    *("product", "direct_status", "direct_code", "graph_status", "approved", "via"),
    *("graph_component", "reason", "next_steps"),
)
HEX64 = re.compile(r"^[a-f0-9]{64}$")
SOLO = "solo:"


def _status(usable: int, total: int, words: tuple[str, str, str]) -> str:
    return words[0] if usable == total else words[2] if usable == 0 else words[1]


def _steps(photos: Sequence[Photo]) -> list[dict[str, Any]]:
    """The next steps of a component: each action once, with the photos that need it."""
    needing: dict[str, list[str]] = {}
    for photo in photos:
        if photo.reason is not None:
            for action in actions(photo.reason, photo.direct == "reviewable"):
                needing.setdefault(action, []).append(photo.attempt or photo.image_id)
    return [
        {"action": a, "description": ACTIONS[a][0], "photos": p, "command": command(a, p)}
        for a, p in needing.items()
    ]


def _component(cid: str, photos: Sequence[Photo]) -> dict[str, Any]:
    usable = sum(p.usable for p in photos)
    return {
        "component_id": cid,
        "status": _status(usable, len(photos), ("resolved", "partial", "unresolved")),
        "photos": [p.image_id for p in photos],
        "usable": usable,
        "unusable": len(photos) - usable,
        "graph_components": sorted({p.graph_component for p in photos if p.graph_component}),
        "next_steps": _steps(photos),
    }


def _row(photo: Photo) -> dict[str, Any]:
    reason = photo.reason
    return {
        "image_id": photo.image_id,
        "name": photo.name,
        "relative_path": photo.relative_path,
        "attempt": photo.attempt,
        "component_id": photo.component_id,
        "usable": photo.usable,
        "origin": photo.origin,
        "product": photo.product,
        "direct_status": photo.direct,
        "direct_code": photo.code,
        "graph_status": photo.graph,
        "approved": photo.approved,
        "via": photo.via,
        "graph_component": photo.graph_component,
        "reason": reason,
        "next_steps": [] if reason is None else list(actions(reason, photo.direct == "reviewable")),
    }


def _summary(photos: Sequence[Photo], components: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    usable = [p for p in photos if p.usable]
    states = Counter(c["status"] for c in components)
    return {
        "photos": len(photos),
        "usable": len(usable),
        "unusable": len(photos) - len(usable),
        "by_origin": {
            o: sum(p.origin == o for p in usable) for o in ("direct", "approved", "graph")
        },
        "by_product": {
            "orthophoto": sum(p.product == "orthophoto" for p in usable),
            "homography": sum(p.product == "homography" for p in usable),
            "not_rendered": sum(p.product is None for p in usable),
        },
        "components": {s: states[s] for s in ("resolved", "partial", "unresolved")},
        "reasons": dict(sorted(Counter(p.reason for p in photos if p.reason).items())),
    }


SHAPES = {"image_results": {"sha256"}, "graph": {"graph_id", "sha256"}, "components": {"sha256"}}


def _source(key: str, value: Any) -> bool:
    """A source is null (only graph and components) or its keys with a SHA-256."""
    if value is None:
        return key != "image_results"
    shaped = isinstance(value, Mapping) and set(value) == SHAPES[key]
    return (
        shaped
        and all(isinstance(value[k], str) and value[k] for k in value)
        and bool(HEX64.match(value["sha256"]))
    )


def _sources(sources: Mapping[str, Any], photos: Sequence[Photo]) -> dict[str, Any]:
    if not isinstance(sources, Mapping) or set(sources) != set(SHAPES):
        raise LotError("sources: chaves devem ser image_results, graph e components")
    if not all(_source(k, v) for k, v in sources.items()):
        raise LotError("sources: forma ou SHA-256 inválidos")
    cited = {"graph": any(p.graph for p in photos), "components": any(p.component for p in photos)}
    if any(used and sources[k] is None for k, used in cited.items()):
        raise LotError("sources: foto cita grafo ou componentes sem a fonte")
    return {k: None if v is None else dict(v) for k, v in sources.items()}


def changes(earlier: Mapping[str, Any], photos: Iterable[Photo]) -> dict[str, Any]:
    """What a retry changed against the lot result before it (D5)."""
    before = {r["image_id"]: r["usable"] for r in earlier["photos"]}
    now = {p.image_id: p.usable for p in photos}
    return {
        "recovered": sorted(i for i, u in now.items() if u and not before.get(i, False)),
        "lost": sorted(i for i, u in now.items() if not u and before.get(i, False)),
        "kept_usable": sum(u and before.get(i, False) for i, u in now.items()),
    }


def _retry(previous: Any, change: Any, photos: Sequence[Photo]) -> None:
    if (previous is None) != (change is None):
        raise LotError("previous e changes vêm juntos")
    if previous is None:
        return
    if set(previous) != {"lot_id", "sha256"} or not HEX64.match(str(previous["sha256"])):
        raise LotError("previous: lot_id e sha256")
    usable = {p.image_id for p in photos if p.usable}
    unusable = {p.image_id for p in photos} - usable
    if (
        set(change) != {"recovered", "lost", "kept_usable"}
        or not set(change["recovered"]) <= usable
        or not set(change["lost"]) <= unusable
        or not 0 <= change["kept_usable"] <= len(usable) - len(change["recovered"])
    ):
        raise LotError("changes: não confere com as fotos")


def build(
    head: Mapping[str, Any],
    photos: Sequence[Photo],
    sources: Mapping[str, Any],
    previous: Mapping[str, Any] | None = None,
    change: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The lot result of these photos; `head` holds lot_id and created_at."""
    ids = [p.image_id for p in photos]
    if not photos or len(set(ids)) != len(ids):
        raise LotError("lote sem fotos ou com foto repetida")
    if any(p.component and p.component.startswith(SOLO) for p in photos):
        raise LotError(f"componente provisório não pode começar com {SOLO!r}")
    _retry(previous, change, photos)
    ordered = sorted(photos, key=lambda p: (p.component_id, p.image_id))
    by: dict[str, list[Photo]] = {}
    for photo in ordered:
        by.setdefault(photo.component_id, []).append(photo)
    components = [_component(cid, mine) for cid, mine in by.items()]
    usable = sum(p.usable for p in photos)
    words = ("succeeded", "partially_succeeded", "failed")
    return {
        "schema_version": SCHEMA_VERSION,
        "lot_id": str(head["lot_id"]),
        "created_at": str(head["created_at"]),
        "status": _status(usable, len(photos), words),
        "steps_version": STEPS_VERSION,
        "sources": _sources(sources, photos),
        "summary": _summary(photos, components),
        "components": components,
        "photos": [_row(p) for p in ordered],
        "previous": None if previous is None else dict(previous),
        "changes": None if change is None else dict(change),
    }


def _photo(row: Mapping[str, Any]) -> Photo:
    if not isinstance(row, Mapping) or set(row) != set(PHOTO_KEYS):
        raise LotError(f"foto: chaves devem ser exatamente {', '.join(PHOTO_KEYS)}")
    if row["direct_status"] not in DIRECT or row["graph_status"] not in (*GRAPH, None):
        raise LotError(f"foto {row['image_id']}: estado desconhecido")
    component = str(row["component_id"])
    return Photo(
        image_id=str(row["image_id"]),
        name=str(row["name"]),
        relative_path=str(row["relative_path"]),
        attempt=row["attempt"],
        direct=row["direct_status"],
        code=row["direct_code"],
        graph=row["graph_status"],
        approved=bool(row["approved"]),
        via=row["via"],
        graph_reason=row["reason"] if row["graph_status"] == "unresolved" else None,
        graph_component=row["graph_component"],
        component=None if component.startswith(SOLO) else component,
        product=row["product"],
    )


def parse_lot(document: Any) -> dict[str, Any]:
    """A stored lot result, checked: it must be exactly what its photos give."""
    if not isinstance(document, Mapping) or set(document) != set(KEYS):
        raise LotError(f"resultado do lote: chaves devem ser exatamente {', '.join(KEYS)}")
    if document["schema_version"] != SCHEMA_VERSION or document["steps_version"] != STEPS_VERSION:
        raise LotError(f"resultado do lote: versões devem ser {SCHEMA_VERSION}/{STEPS_VERSION}")
    if not isinstance(document["photos"], list):
        raise LotError("resultado do lote: photos deve ser uma lista")
    photos = [_photo(row) for row in document["photos"]]
    rebuilt = build(document, photos, document["sources"], document["previous"],
                    document["changes"])  # fmt: skip
    if rebuilt != dict(document):
        raise LotError("resultado do lote: estados, contagens ou passos não batem com as fotos")
    return rebuilt
