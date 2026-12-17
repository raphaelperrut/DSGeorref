"""Where each source of the scene search is looked up (EPIC-059 Lote 2, ADR-068 D3).

`scene-catalogues` 1.0.0 names, for every source of a `source-search-profile`, how its
catalogue is reached:
- `stac`: a STAC collection, through an EPIC-058 `stac-provider` configuration (a path
  relative to this file), keeping only the items whose id starts with one of
  `id_prefixes` (none: every item), as for the Landsat 4/5 TM among all the Landsat of
  the INPE's `landsat-2`;
- `none`: not searched here, with the reason (an account to search, no catalogue API).

A source the Owner has downloaded is searched in a local folder instead (`--folder
SOURCE=DIR`, any kind): `local-scenes` 1.0.0 (`dsgeorref-scenes.json` in the folder)
lists its scenes, each a GeoTIFF with its date and, when known, its cloud cover.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..search import SearchError
from ..search.fields import ID, field, number, text
from .errors import SceneError
from .profile import SourceSearchProfile

CATALOGUES_VERSION = "1.0.0"
LOCAL_VERSION = "1.0.0"
LOCAL_INDEX = "dsgeorref-scenes.json"
KINDS = ("stac", "none")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}")
PREFIX = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
FILE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9._/-]{1,255}\.(?i:tiff?)$")  # .TIF of the SWH


@dataclass(frozen=True)
class Catalogue:
    source_id: str
    kind: str
    provider: str | None  # stac: the stac-provider configuration, relative to the file
    id_prefixes: tuple[str, ...]
    reason: str | None  # none: why the source is not searched here


@dataclass(frozen=True)
class LocalScene:
    scene_id: str
    file: str  # relative to the folder
    datetime: str
    cloud: float | None


def _catalogue(raw: Any, where: str) -> Catalogue:
    source_id, kind = text(raw, "source_id", where, ID), text(raw, "kind", where)
    if kind not in KINDS:
        raise SearchError(f"{where}: kind deve ser um de {', '.join(KINDS)}")
    if kind == "none":
        return Catalogue(source_id, kind, None, (), text(raw, "reason", where))
    prefixes = field(raw, "id_prefixes", list, where)
    if not all(isinstance(p, str) and PREFIX.match(p) for p in prefixes):
        raise SearchError(f"{where}: id_prefixes inválido")
    return Catalogue(source_id, kind, text(raw, "provider", where), tuple(prefixes), None)


def _catalogues(raw: Any, profile: SourceSearchProfile) -> dict[str, Catalogue]:
    where = "scene-catalogues"
    if text(raw, "schema_version", where) != CATALOGUES_VERSION:
        raise SearchError(f"{where}: schema_version deve ser {CATALOGUES_VERSION}")
    text(raw, "catalogues_id", where)
    found: dict[str, Catalogue] = {}
    for index, entry in enumerate(field(raw, "sources", list, where)):
        catalogue = _catalogue(entry, f"{where}.sources[{index}]")
        if catalogue.source_id in found:
            raise SearchError(f"{where}: fonte repetida: {catalogue.source_id}")
        found[catalogue.source_id] = catalogue
    missing = [s.source_id for s in profile.sources if s.source_id not in found]
    if missing:
        raise SearchError(f"{where}: fontes do perfil sem catálogo: {', '.join(missing)}")
    return found


def parse_catalogues(raw: Any, profile: SourceSearchProfile) -> dict[str, Catalogue]:
    """Every source of the profile with its catalogue (fail-closed)."""
    try:
        return _catalogues(raw, profile)
    except SearchError as error:
        raise SceneError(str(error)) from error


def _local_scene(raw: Any, where: str) -> LocalScene:
    cloud = raw.get("cloud") if isinstance(raw, Mapping) else None
    return LocalScene(
        text(raw, "scene_id", where),
        text(raw, "file", where, FILE),
        text(raw, "datetime", where, DATE),
        None if cloud is None else number(raw, "cloud", where, 0, 100),
    )


def _local(raw: Any, source_id: str) -> list[LocalScene]:
    where = LOCAL_INDEX
    if text(raw, "schema_version", where) != LOCAL_VERSION:
        raise SearchError(f"{where}: schema_version deve ser {LOCAL_VERSION}")
    if text(raw, "source_id", where, ID) != source_id:
        raise SearchError(f"{where}: a pasta é de outra fonte, não de {source_id}")
    scenes = [
        _local_scene(s, f"{where}.scenes[{i}]")
        for i, s in enumerate(field(raw, "scenes", list, where))
    ]
    if len({s.scene_id for s in scenes}) != len(scenes):
        raise SearchError(f"{where}: scene_id repetido")
    return scenes


def parse_local_scenes(raw: Any, source_id: str) -> list[LocalScene]:
    """The scenes of a local folder of one source (fail-closed)."""
    try:
        return _local(raw, source_id)
    except SearchError as error:
        raise SceneError(str(error)) from error
