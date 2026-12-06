"""The search request (EPIC-022 Lote 1): targets with a location prior, local references.

A prior is one of: a map sheet (INOM computed, MI through the sheet table), a bounding
box, a point with an uncertainty radius, or `unknown`. `unknown` parses (the contract
reserves it) and the search refuses it with an explicit code until the national
screening exists (relative mosaic, BC-008); it is never silently widened.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SearchError
from .fields import EPSG, HEX64, ID, bounds, field, integer, number, positive, text

REQUEST_SCHEMA_VERSION = "1.0.0"
USES = ("localization", "matching")


@dataclass(frozen=True)
class Prior:
    kind: str  # sheet | bbox | point | unknown
    system: str | None = None  # sheet: INOM | MI
    code: str | None = None
    crs: str | None = None  # bbox, point
    bounds: tuple[float, float, float, float] | None = None
    point: tuple[float, float] | None = None
    uncertainty_m: float | None = None


@dataclass(frozen=True)
class Target:
    target_id: str
    sha256: str
    size: tuple[int, int]  # width, height in pixels
    gsd_m: float
    prior: Prior

    @property
    def footprint_m(self) -> tuple[float, float]:
        return self.size[0] * self.gsd_m, self.size[1] * self.gsd_m


@dataclass(frozen=True)
class Reference:
    asset_id: str
    sha256: str
    crs: str
    bounds: tuple[float, float, float, float]
    gsd_m: float
    uses: tuple[str, ...]


@dataclass(frozen=True)
class SearchRequest:
    request_id: str
    targets: tuple[Target, ...]
    references: tuple[Reference, ...]


def _prior(record: Any, where: str) -> Prior:
    kind = text(record, "kind", where)
    if kind == "unknown":
        return Prior("unknown")
    if kind == "sheet":
        system = text(record, "system", where)
        if system not in ("INOM", "MI"):
            raise SearchError(f"{where}: system deve ser INOM ou MI")
        return Prior("sheet", system=system, code=text(record, "code", where))
    if kind == "bbox":
        return Prior(
            "bbox", crs=text(record, "crs", where, EPSG), bounds=bounds(record, "bounds", where)
        )
    if kind == "point":
        xy = (number(record, "x", where), number(record, "y", where))
        return Prior(
            "point",
            crs=text(record, "crs", where, EPSG),
            point=xy,
            uncertainty_m=positive(record, "uncertainty_m", where),
        )
    raise SearchError(f"{where}: prior.kind desconhecido: {kind!r}")


def _target(record: Any) -> Target:
    where = f"alvo {record.get('target_id') if isinstance(record, Mapping) else '?'}"
    return Target(
        target_id=text(record, "target_id", where, ID),
        sha256=text(record, "sha256", where, HEX64),
        size=(integer(record, "width", where, 1), integer(record, "height", where, 1)),
        gsd_m=positive(record, "gsd_m", where),
        prior=_prior(field(record, "prior", Mapping, where), f"{where}.prior"),
    )


def _reference(record: Any) -> Reference:
    where = f"referência {record.get('asset_id') if isinstance(record, Mapping) else '?'}"
    uses = tuple(field(record, "uses", list, where))
    if not uses or len(set(uses)) != len(uses) or any(u not in USES for u in uses):
        raise SearchError(f"{where}: uses deve listar localization e/ou matching")
    return Reference(
        asset_id=text(record, "asset_id", where, ID),
        sha256=text(record, "sha256", where, HEX64),
        crs=text(record, "crs", where, EPSG),
        bounds=bounds(record, "bounds", where),
        gsd_m=positive(record, "gsd_m", where),
        uses=uses,
    )


def parse_request(document: Any) -> SearchRequest:
    where = "pedido"
    if field(document, "schema_version", str, where) != REQUEST_SCHEMA_VERSION:
        raise SearchError(f"{where}: schema_version deve ser {REQUEST_SCHEMA_VERSION}")
    targets = tuple(_target(t) for t in field(document, "targets", list, where))
    references = tuple(_reference(r) for r in field(document, "references", list, where))
    for name, ids in (
        ("alvo", [t.target_id for t in targets]),
        ("referência", [r.asset_id for r in references]),
    ):
        if not ids or len(set(ids)) != len(ids):
            raise SearchError(f"{where}: {name} ausente ou repetido")
    return SearchRequest(text(document, "request_id", where, ID), targets, references)
