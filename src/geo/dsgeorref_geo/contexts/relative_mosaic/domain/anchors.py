"""The anchors of a relative mosaic (EPIC-099, ADR-076 D1, REQ-ANC-001): points of its photos
whose place on the ground is known, each with where it came from and how far it may be off.

- `accepted`, `reviewable`: control points of a photo already delivered, by its SGV verdict;
- `operator`: points a person placed on the photo (QGIS);
- `reading`: where what is written on the photo puts its centre. Always weak: it pulls a photo
  nothing else holds, and never makes a mosaic anchored.

A photo gives at most one point per cell of a grid over it: many points in a corner say no
more than one. An anchor set is never changed: another choice of anchors is another set.
"""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import hypot
from typing import Any

from .profile import MosaicError

ANCHOR_SET_VERSION = "1.0.0"
KINDS = ("accepted", "reviewable", "operator", "reading")
HOLDING = ("accepted", "reviewable", "operator")
Point = tuple[float, float]


@dataclass(frozen=True)
class Anchor:
    photo: str
    kind: str
    pixel: Point  # column, row of the photo at full resolution
    ground: Point  # east, north in the CRS of the set
    sigma_m: float
    source: str  # SHA-256 of the file it came from


def anchor_id(anchor: Anchor) -> str:
    key = f"{anchor.photo}|{anchor.kind}|{anchor.pixel!r}|{anchor.ground!r}"
    return "anc-" + hashlib.sha256(key.encode()).hexdigest()[:16]


def cell(pixel: Point, size: tuple[int, int], cells: int) -> tuple[int, int]:
    column, row = (int(cells * pixel[k] / size[k]) for k in (0, 1))
    return min(cells - 1, max(0, column)), min(cells - 1, max(0, row))


def spread(
    points: Iterable[tuple[Point, Point]], size: tuple[int, int], cells: int
) -> list[tuple[Point, Point]]:
    """At most one point per cell of a `cells` x `cells` grid, the closest to its middle."""
    best: dict[tuple[int, int], tuple[float, tuple[Point, Point]]] = {}
    for pixel, ground in points:
        if not (0 <= pixel[0] <= size[0] and 0 <= pixel[1] <= size[1]):
            raise MosaicError(f"ponto fora da foto: {pixel}")
        where = cell(pixel, size, cells)
        middle = [(where[k] + 0.5) * size[k] / cells for k in (0, 1)]
        off = hypot(pixel[0] - middle[0], pixel[1] - middle[1])
        if where not in best or (off, (pixel, ground)) < best[where]:
            best[where] = (off, (pixel, ground))
    return [best[where][1] for where in sorted(best)]


def coverage(
    anchors: Sequence[Anchor], sizes: Mapping[str, tuple[int, int]], cells: int
) -> list[dict[str, Any]]:
    """Per anchored photo: its kind, its anchors, and the share of its grid they are in."""
    rows = []
    for photo in sorted({a.photo for a in anchors}):
        mine = [a for a in anchors if a.photo == photo]
        seen = {cell(a.pixel, sizes[photo], cells) for a in mine}
        rows.append({"photo": photo, "kinds": sorted({a.kind for a in mine}),
                     "anchors": len(mine), "coverage": round(len(seen) / cells**2, 3)})  # fmt: skip
    return rows


def set_document(
    anchors: Sequence[Anchor],
    sizes: Mapping[str, tuple[int, int]],
    cells: int,
    head: Mapping[str, Any],
) -> dict[str, Any]:
    """`head`: mosaic, crs, profile, sources (path and SHA-256), unsettled, previous."""
    ordered = sorted(anchors, key=lambda a: (a.photo, a.kind, a.pixel, a.ground))
    return {
        "schema_version": ANCHOR_SET_VERSION,
        **head,
        "anchors": [
            {"anchor_id": anchor_id(a), "photo": a.photo, "kind": a.kind, "pixel": list(a.pixel),
             "ground": list(a.ground), "sigma_m": a.sigma_m, "source_sha256": a.source}
            for a in ordered
        ],
        "photos": coverage(ordered, sizes, cells),
    }  # fmt: skip


def parse_set(document: Any, sizes: Mapping[str, tuple[int, int]]) -> list[Anchor]:
    """The anchors of a stored set, each checked: a photo of the mosaic, a known kind, a source
    listed in the set, an uncertainty, and the id its own content gives."""
    if document["schema_version"] != ANCHOR_SET_VERSION:
        raise MosaicError(f"âncoras: schema_version deve ser {ANCHOR_SET_VERSION}")
    sources = {s["sha256"] for s in document["sources"]}
    anchors = []
    for row in document["anchors"]:
        pixel, ground = ((float(row[k][0]), float(row[k][1])) for k in ("pixel", "ground"))
        anchor = Anchor(row["photo"], row["kind"], pixel, ground,
                        float(row["sigma_m"]), row["source_sha256"])  # fmt: skip
        name = row["anchor_id"]
        if anchor.photo not in sizes or anchor.kind not in KINDS or not anchor.sigma_m > 0:
            raise MosaicError(f"âncora {name}: foto, tipo ou incerteza inválidos")
        if anchor.source not in sources or name != anchor_id(anchor):
            raise MosaicError(f"âncora {name}: origem desconhecida ou conteúdo alterado")
        anchors.append(anchor)
    if len({a["anchor_id"] for a in document["anchors"]}) != len(anchors):
        raise MosaicError("âncoras repetidas")
    return anchors
