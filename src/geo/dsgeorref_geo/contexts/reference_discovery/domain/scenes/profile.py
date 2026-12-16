"""The profile of the reference scene search, `source-search-profile` 1.0.0 (EPIC-059 Lote 1,
ADR-068 D3 to D5).

- `sources`, in the order they are preferred: id, label, sensor, ground sample distance, the
  years the source covers, how it is accessed (`public`, `account`: an account or a login is
  needed; `mirror`: a local folder) and the provider and asset class of its offers
  (EPIC-058 capabilities).
- `weights` of the explainable score: coverage, cloud, epoch, resolution, source.
- `epoch_scale_years` (the epoch score is 1 / (1 + years away / scale)),
  `default_epoch_year` (without an epoch, the distance is to this year: a year before every
  source prefers the oldest scene, the Owner's rule of 05/12/2026) and `unknown_cloud` (the
  cloud cover assumed for a scene that does not state it).
- `grid` (points per side of an area) and `min_coverage` (the fraction of its points a photo
  needs covered).
- `steps` of the bounded expansion: maximum cloud, epoch margin in years (null: any year),
  the sources admitted and how many times its uncertainty a photo's area grows (never less
  than the step before: a step widens the search, it never narrows the area to cover).
- `budget`: catalogue queries, scenes chosen and bytes of the scenes chosen.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from ..search import SearchError
from ..search.fields import ID, field, integer, number, positive, text
from .errors import SceneError

PROFILE_VERSION = "1.0.0"
ACCESS = ("public", "account", "mirror")
WEIGHTS = ("coverage", "cloud", "epoch", "resolution", "source")
KEYS = {"schema_version", "profile_id", "profile_version", "provisional", "sources", "weights"}
KEYS |= {"epoch_scale_years", "default_epoch_year", "unknown_cloud", "grid", "min_coverage"}
KEYS |= {"steps", "budget"}


@dataclass(frozen=True)
class Source:
    source_id: str
    label: str
    sensor: str
    gsd_m: float
    years: tuple[int, int | None]
    access: str
    provider_id: str
    class_id: str


@dataclass(frozen=True)
class Step:
    max_cloud: float
    epoch_margin_years: int | None
    sources: tuple[str, ...]
    aoi_growth: float


@dataclass(frozen=True)
class Budget:
    queries: int
    scenes: int
    bytes: int


@dataclass(frozen=True)
class SourceSearchProfile:
    profile_id: str
    profile_version: str
    provisional: bool
    sources: tuple[Source, ...]
    weights: Mapping[str, float]
    epoch_scale_years: float
    default_epoch_year: int
    unknown_cloud: float
    grid: int
    min_coverage: float
    steps: tuple[Step, ...]
    budget: Budget

    def source(self, source_id: str) -> Source:
        return next(s for s in self.sources if s.source_id == source_id)


def _source(raw: Any, where: str) -> Source:
    years = field(raw, "years", list, where)
    if (
        len(years) != 2
        or not isinstance(years[0], int)
        or not (years[1] is None or (isinstance(years[1], int) and years[1] >= years[0]))
    ):
        raise SceneError(f"{where}: years deve ser [início, fim ou null]")
    access = text(raw, "access", where)
    if access not in ACCESS:
        raise SceneError(f"{where}: access deve ser {', '.join(ACCESS)}")
    return Source(
        text(raw, "source_id", where, ID),
        text(raw, "label", where),
        text(raw, "sensor", where),
        positive(raw, "gsd_m", where),
        (years[0], years[1]),
        access,
        text(raw, "provider_id", where, ID),
        text(raw, "class_id", where, ID),
    )


def _step(raw: Any, where: str, known: set[str]) -> Step:
    margin = field(raw, "epoch_margin_years", (int, type(None)), where)
    sources = tuple(field(raw, "sources", list, where))
    if not sources or not set(sources) <= known or len(set(sources)) != len(sources):
        raise SceneError(f"{where}: sources deve citar fontes do perfil, sem repetir")
    if margin is not None and margin < 0:
        raise SceneError(f"{where}: epoch_margin_years não pode ser negativo")
    growth = number(raw, "aoi_growth", where, 0.0)
    return Step(number(raw, "max_cloud", where, 0.0, 100.0), margin, sources, growth)


def _weights(raw: Any, where: str) -> dict[str, float]:
    given = field(raw, "weights", Mapping, where)
    weights = {k: number(given, k, f"{where}.weights", 0.0) for k in WEIGHTS}
    if set(given) != set(WEIGHTS) or not sum(weights.values()) > 0:
        raise SceneError(f"{where}: weights deve ter {', '.join(WEIGHTS)}, com soma positiva")
    return weights


def _budget(raw: Any, where: str) -> Budget:
    given = field(raw, "budget", Mapping, where)
    if set(given) != {"queries", "scenes", "bytes"}:
        raise SceneError(f"{where}: budget deve ter queries, scenes e bytes")
    found = {k: integer(given, k, f"{where}.budget", 1) for k in ("queries", "scenes", "bytes")}
    return Budget(found["queries"], found["scenes"], found["bytes"])


def _parse(raw: Any) -> SourceSearchProfile:
    where = "perfil de busca de cenas"
    if not isinstance(raw, Mapping) or set(raw) != KEYS:
        raise SceneError(f"{where}: campos devem ser exatamente {', '.join(sorted(KEYS))}")
    if raw["schema_version"] != PROFILE_VERSION:
        raise SceneError(f"{where}: versão {PROFILE_VERSION} esperada")
    sources = tuple(_source(s, f"{where}.sources") for s in field(raw, "sources", list, where))
    known = {s.source_id for s in sources}
    steps = tuple(_step(s, f"{where}.steps", known) for s in field(raw, "steps", list, where))
    if not sources or len(known) != len(sources) or not steps:
        raise SceneError(f"{where}: fontes vazias ou repetidas, ou nenhum degrau")
    if any(b.aoi_growth < a.aoi_growth for a, b in pairwise(steps)):
        raise SceneError(f"{where}: um degrau não pode encolher a área (aoi_growth)")
    return SourceSearchProfile(
        text(raw, "profile_id", where, ID),
        text(raw, "profile_version", where),
        field(raw, "provisional", bool, where),
        sources,
        _weights(raw, where),
        positive(raw, "epoch_scale_years", where),
        integer(raw, "default_epoch_year", where, 1),
        number(raw, "unknown_cloud", where, 0.0, 100.0),
        integer(raw, "grid", where, 2),
        number(raw, "min_coverage", where, 0.0, 1.0),
        steps,
        _budget(raw, where),
    )


def parse_source_profile(raw: Any) -> SourceSearchProfile:
    """A `source-search-profile` 1.0.0 document (fail-closed)."""
    try:
        return _parse(raw)
    except SearchError as error:
        raise SceneError(str(error)) from error
