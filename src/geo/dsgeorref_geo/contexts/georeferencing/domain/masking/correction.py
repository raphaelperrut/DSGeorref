"""The operator's correction of an analysis mask (EPIC-045 Lote 3, ADR-055, REQ-MSK-003).

A correction never changes the photo nor the mask it corrects: it makes a new version.
The `mask-correction` 1.0.0 document names the version it corrects (`parent_sha256`, the
SHA-256 of that analysis-mask.json), who corrects (`author`), why (`reason`), when
(`created`, a date the operator gives: nothing here reads a clock) and the polygons, in
order, each with the class its pixels become. Polygons are in photo pixels, corner
origin (as the mask); a pixel belongs to a polygon when its centre is inside, and a later
polygon wins over an earlier one.

The new analysis-mask keeps the parent's photo, profile, algorithm and tone limits, and
recomputes the border depths and the class shares; `parent_sha256` points to the parent
and `corrections` is the parent's history plus this correction (its SHA-256, author,
reason, date, polygon count and how many pixels changed). A correction that leaves no
terrain at all is refused.
"""

import datetime
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..homography.errors import GeoreferencingError
from ..homography.fields import field
from .model import CLASSES, Classes, MaskRefused, areas, depths

CORRECTION_SCHEMA_VERSION = "1.0.0"
KEYS = {"schema_version", "parent_sha256", "author", "reason", "created", "polygons"}
BY_NAME = {name: int(value) for value, name in CLASSES.items()}
MAX_POLYGONS, MAX_POINTS = 256, 4096

Point = tuple[float, float]


@dataclass(frozen=True)
class Polygon:
    value: int  # the class its pixels become
    points: tuple[Point, ...]


@dataclass(frozen=True)
class Correction:
    parent_sha256: str
    author: str
    reason: str
    created: str
    polygons: tuple[Polygon, ...]

    def check_inside(self, width: int, height: int) -> None:
        for polygon in self.polygons:
            for x, y in polygon.points:
                if not (0 <= x <= width and 0 <= y <= height):
                    raise MaskRefused("polígono fora da foto")


def _text(record: Mapping[str, Any], key: str, w: str, limit: int) -> str:
    value: str = field(record, key, str, w).strip()
    if not 0 < len(value) <= limit:
        raise GeoreferencingError(f"{w}: {key} vazio ou longo demais")
    return value


def _polygon(record: Any, w: str) -> Polygon:
    name = field(record, "class", str, w)
    if name not in BY_NAME or set(record) != {"class", "points"}:
        raise GeoreferencingError(f"{w}: classe inválida ou chaves inesperadas")
    raw = field(record, "points", list, w)
    if not 3 <= len(raw) <= MAX_POINTS:
        raise GeoreferencingError(f"{w}: polígono precisa de 3 a {MAX_POINTS} pontos")
    points = []
    for item in raw:
        if not (isinstance(item, list) and len(item) == 2):
            raise GeoreferencingError(f"{w}: ponto deve ser [coluna, linha]")
        x, y = (float(v) if type(v) in (int, float) else math.nan for v in item)
        if not (math.isfinite(x) and math.isfinite(y)):
            raise GeoreferencingError(f"{w}: coordenada inválida")
        points.append((x, y))
    return Polygon(BY_NAME[name], tuple(points))


def parse_correction(document: Any) -> Correction:
    w = "correção de máscara"
    if not isinstance(document, Mapping) or set(document) != KEYS:
        raise GeoreferencingError(f"{w}: chaves devem ser exatamente {', '.join(sorted(KEYS))}")
    if document["schema_version"] != CORRECTION_SCHEMA_VERSION:
        raise GeoreferencingError(f"{w}: schema_version deve ser {CORRECTION_SCHEMA_VERSION}")
    parent = field(document, "parent_sha256", str, w)
    if len(parent) != 64 or any(c not in "0123456789abcdef" for c in parent):
        raise GeoreferencingError(f"{w}: parent_sha256 inválido")
    created = field(document, "created", str, w)
    try:
        datetime.date.fromisoformat(created)
    except ValueError as error:
        raise GeoreferencingError(f"{w}: created deve ser uma data AAAA-MM-DD") from error
    polygons = field(document, "polygons", list, w)
    if not 1 <= len(polygons) <= MAX_POLYGONS:
        raise GeoreferencingError(f"{w}: de 1 a {MAX_POLYGONS} polígonos")
    return Correction(
        parent_sha256=parent,
        author=_text(document, "author", w, 120),
        reason=_text(document, "reason", w, 500),
        created=created,
        polygons=tuple(_polygon(p, f"{w}.polygons[{i}]") for i, p in enumerate(polygons)),
    )


def corrected_document(
    parent: Mapping[str, Any],
    classes: Classes,
    record: Mapping[str, Any],
    raster: Mapping[str, str],
) -> dict[str, Any]:
    """The new version: `parent` (its document), `classes` (full size, corrected),
    `record` (sha256, correction and changed_px), `raster` (name and SHA-256)."""
    share = areas(classes)
    if share["terrain"] == 0:
        raise MaskRefused("a correção não deixaria terreno nenhum")
    correction: Correction = record["correction"]
    entry = {
        "sha256": record["sha256"],
        "author": correction.author,
        "reason": correction.reason,
        "created": correction.created,
        "polygons": len(correction.polygons),
        "changed_px": int(record["changed_px"]),
    }
    return {
        **{k: parent[k] for k in ("schema_version", "photo", "profile", "algorithm")},
        "classes": dict(CLASSES),
        "tones": dict(parent["tones"]),
        "border_px": depths(classes, 1.0),
        "areas": share,
        "raster": dict(raster),
        "parent_sha256": correction.parent_sha256,
        "corrections": [*parent["corrections"], entry],
    }
