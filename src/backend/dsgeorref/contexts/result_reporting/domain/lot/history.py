"""The reports of a lot over time (EPIC-102 Lote 1, ADR-078 D1, REQ-RMR-001): each one is kept as
it was written, says which came before it and what changed since. The delivery always shows the
current one, with the list of all.

What changed is told photo by photo: the ones that entered, the ones that left, and the ones
delivered with another verdict, another reference or another image.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.readme import Lot

VERSION = "1.0.0"
COMPARED = ("verdict", "reference", "orthophoto", "images")


def content(lot: Lot, images: Mapping[str, Sequence[str]], facts_sha256: str) -> dict[str, Any]:
    """What a report says, as far as another one is compared with it. `images`: the SHA-256 of
    the GeoTIFFs of each photo; `facts_sha256`: of everything the page shows."""
    return {
        "photos": [
            {"name": p.name, "verdict": p.verdict, "reference": p.reference,
             "orthophoto": p.orthophoto, "images": list(images.get(p.name, ()))}
            for p in lot.photos
        ],
        "missing": list(lot.missing),
        "facts_sha256": facts_sha256,
    }  # fmt: skip


def changes(before: Mapping[str, Any] | None, now: Mapping[str, Any]) -> dict[str, Any]:
    old = {} if before is None else {p["name"]: p for p in before["photos"]}
    new = {p["name"]: p for p in now["photos"]}
    return {
        "entered": sorted(set(new) - set(old)),
        "left": sorted(set(old) - set(new)),
        "changed": [
            {"name": name, "what": what}
            for name in sorted(set(new) & set(old))
            if (what := [k for k in COMPARED if new[name][k] != old[name][k]])
        ],
    }


def build(
    head: Mapping[str, Any],
    now: Mapping[str, Any],
    sources: Mapping[str, Any],
    before: tuple[Mapping[str, Any], str] | None,
) -> dict[str, Any]:
    """The report after `before` (it and its SHA-256). `head`: lot_id and created_at."""
    earlier, sha = before or (None, None)
    return {
        "schema_version": VERSION,
        "number": 1 if earlier is None else int(earlier["number"]) + 1,
        **head,
        "previous": None if earlier is None else {"number": earlier["number"], "sha256": sha},
        "changes": changes(None if earlier is None else earlier["content"], now),
        "content": dict(now),
        "sources": dict(sources),
    }


def row(report: Mapping[str, Any]) -> dict[str, Any]:
    """A report in the list of all: how many of each, and no names."""
    photos, told = report["content"]["photos"], report["changes"]
    return {
        "number": report["number"],
        "created_at": report["created_at"],
        "photos": len(photos),
        "accepted": sum(p["verdict"] == "accepted" for p in photos),
        "entered": len(told["entered"]),
        "left": len(told["left"]),
        "changed": len(told["changed"]),
    }
