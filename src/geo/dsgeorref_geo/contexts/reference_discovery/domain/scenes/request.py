"""The request of a reference scene search, `scene-search-request` 1.0.0, and the scenes the
catalogues answer with (EPIC-059 Lote 1, ADR-068 D2, D3).

A request names the lot, its epoch (a range of years, or null) and each photo: its probable
area as a box in degrees (EPSG:4326: west, south, east, north), or `unknown` (refused until
the national screening of EPIC-098), its uncertainty in metres and the sources already tried
for it without success (`exclude_sources`: a photo the CBERS could not georeference looks
for an alternative source, ADR-068 D9).

A scene, as a catalogue adapter gives it: id, source, acquisition date (ISO, its year is the
scene's), cloud cover (or null), footprint ring in degrees, URL, size in bytes (or null) and
its availability as the EPIC-058 gateway decides it (`available` or the state that blocks it,
such as `requires_authorization` for a source that needs an account).
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..search import SearchError
from ..search.fields import ID, bounds, field, number, text
from .errors import SceneError
from .geometry import Box, Point

REQUEST_VERSION = "1.0.0"
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}")
STATE = re.compile(r"^[a-z][a-z_]{1,63}$")
SCENE_KEYS: tuple[str, ...] = (
    *("scene_id", "source_id", "datetime", "cloud", "footprint", "url", "size_bytes"),
    "availability",
)


@dataclass(frozen=True)
class Photo:
    photo_id: str
    area: Box | None  # None: unknown
    uncertainty_m: float
    exclude_sources: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SceneRequest:
    lot_id: str
    epoch: tuple[int, int] | None
    photos: tuple[Photo, ...]


@dataclass(frozen=True)
class Scene:
    scene_id: str
    source_id: str
    datetime: str
    cloud: float | None
    footprint: tuple[Point, ...]
    url: str
    size_bytes: int | None
    availability: str

    @property
    def year(self) -> int:
        return int(self.datetime[:4])

    def document(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "source_id": self.source_id,
            "datetime": self.datetime,
            "cloud": self.cloud,
            "footprint": [list(p) for p in self.footprint],
            "url": self.url,
            "size_bytes": self.size_bytes,
            "availability": self.availability,
        }


def _area(raw: Any, where: str) -> Box | None:
    area = field(raw, "area", Mapping, where)
    kind = text(area, "kind", f"{where}.area")
    wanted = {"kind", "bounds"} if kind == "bbox" else {"kind"}
    if kind not in ("bbox", "unknown") or set(area) != wanted:
        raise SceneError(f"{where}: area deve ser bbox (com bounds) ou unknown")
    if kind == "unknown":
        return None
    box = bounds(area, "bounds", f"{where}.area")
    if not (box[0] >= -180 and box[2] <= 180 and box[1] >= -90 and box[3] <= 90):
        raise SceneError(f"{where}: bounds fora de EPSG:4326")
    return box


def _photo(raw: Any, where: str) -> Photo:
    if set(raw) != {"photo_id", "area", "uncertainty_m", "exclude_sources"}:
        raise SceneError(
            f"{where}: campos devem ser photo_id, area, uncertainty_m, exclude_sources"
        )
    excluded = field(raw, "exclude_sources", list, where)
    if not all(isinstance(e, str) and ID.match(e) for e in excluded):
        raise SceneError(f"{where}: exclude_sources deve listar ids de fontes")
    uncertainty = number(raw, "uncertainty_m", where, 0.0)
    return Photo(text(raw, "photo_id", where), _area(raw, where), uncertainty, frozenset(excluded))


def _epoch(epoch: Any, where: str) -> tuple[int, int] | None:
    if epoch is None:
        return None
    years = epoch if isinstance(epoch, list) else []
    whole = all(isinstance(y, int) and not isinstance(y, bool) for y in years)
    if len(years) != 2 or not whole or years[0] > years[1]:
        raise SceneError(f"{where}: epoch deve ser [ano inicial, ano final] ou null")
    return years[0], years[1]


def _request(raw: Any) -> SceneRequest:
    where = "pedido de busca de cenas"
    keys = {"schema_version", "lot_id", "epoch", "photos"}
    if not isinstance(raw, Mapping) or set(raw) != keys:
        raise SceneError(f"{where}: campos devem ser exatamente {', '.join(sorted(keys))}")
    if raw["schema_version"] != REQUEST_VERSION:
        raise SceneError(f"{where}: versão {REQUEST_VERSION} esperada")
    epoch = _epoch(raw["epoch"], where)
    photos = tuple(_photo(p, f"{where}.photos") for p in field(raw, "photos", list, where))
    if not photos or len({p.photo_id for p in photos}) != len(photos):
        raise SceneError(f"{where}: fotos vazias ou repetidas")
    return SceneRequest(text(raw, "lot_id", where, ID), epoch, photos)


def parse_scene_request(raw: Any) -> SceneRequest:
    """A `scene-search-request` 1.0.0 document (fail-closed)."""
    try:
        return _request(raw)
    except SearchError as error:
        raise SceneError(str(error)) from error


def _scene(raw: Any) -> Scene:
    where = "cena"
    if not isinstance(raw, Mapping) or set(raw) != set(SCENE_KEYS):
        raise SceneError(f"{where}: campos devem ser exatamente {', '.join(SCENE_KEYS)}")
    ring = field(raw, "footprint", list, where)
    points = tuple(
        (number({"v": p[0]}, "v", where), number({"v": p[1]}, "v", where))
        for p in ring
        if isinstance(p, list) and len(p) == 2
    )
    cloud, size = raw["cloud"], raw["size_bytes"]
    if len(points) != len(ring) or len(points) < 3:
        raise SceneError(f"{where}: footprint deve ser um anel de pelo menos 3 pontos")
    if cloud is not None:
        cloud = number(raw, "cloud", where, 0.0, 100.0)
    if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size < 0):
        raise SceneError(f"{where}: size_bytes deve ser um inteiro ou null")
    return Scene(
        text(raw, "scene_id", where),
        text(raw, "source_id", where, ID),
        text(raw, "datetime", where, DATE),
        cloud,
        points,
        text(raw, "url", where),
        size,
        text(raw, "availability", where, STATE),
    )


def parse_scene(raw: Any) -> Scene:
    """A scene as a catalogue adapter records it (fail-closed)."""
    try:
        return _scene(raw)
    except SearchError as error:
        raise SceneError(str(error)) from error
