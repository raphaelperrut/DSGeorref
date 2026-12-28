"""The catalogues of the scene search (EPIC-059 Lote 2, ADR-068 D3): the `Fetch` of the
domain on STAC collections (EPIC-058 providers) and on local folders.

`CatalogueFetch(catalogues, configs, folders, policy, quarantine)` answers each query of the
search with the scenes of one source over the area (degrees) and the years: the years asked
narrowed to those the source covers (no overlap: nothing asked). A STAC item becomes a scene
with its id, date, cloud cover, footprint, asset URL and size, and the availability the
EPIC-058 gateway decides for its asset under the policy (`requires_authorization` for an
account source such as the USGS MSS: found, never downloaded without the Owner). Items
without a date or a footprint, or whose id is not one the catalogue keeps, are left out.
A source in a local folder answers from its index (`local-scenes`), each GeoTIFF's
footprint read from the file (its grid, or the control points of a level 1A scene); it is
`available`. A source that cannot be searched
(`none`, a refusal of the policy, an unusable answer) answers nothing and says why
(`notes`): one source never stops the search.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError

from ...domain.scenes import Scene, Source
from ...domain.scenes.catalogues import Catalogue, LocalScene
from ...domain.sources import Budget, EgressPolicy, StacConfig, StacItem
from ..sources.addresses import Refused
from ..sources.gateway import SourceGateway
from ..sources.stac import StacProvider
from .positioning import position

Box = tuple[float, float, float, float]
WGS84 = "EPSG:4326"


@dataclass
class Note:
    kind: str
    queries: int = 0
    scenes: int = 0
    problems: list[str] = field(default_factory=list)

    def document(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "queries": self.queries,
            "scenes": self.scenes,
            "problems": self.problems,
        }


def interval(source: Source, years: tuple[int, int] | None) -> str | None:
    """The STAC datetime interval of a query: the years asked within the source's own."""
    start, end = source.years
    if years is not None:
        start = max(start, years[0])
        end = years[1] if end is None else min(end, years[1])
    if end is not None and start > end:
        return None
    last = ".." if end is None else f"{end:04d}-12-31T23:59:59Z"
    return f"{start:04d}-01-01T00:00:00Z/{last}"


def _overlaps(footprint: Sequence[tuple[float, float]], box: Box) -> bool:
    xs, ys = [p[0] for p in footprint], [p[1] for p in footprint]
    return min(xs) <= box[2] and max(xs) >= box[0] and min(ys) <= box[3] and max(ys) >= box[1]


def resolve(folder: Path, name: str) -> Path:
    """The file of the index in the folder, whatever the case of its name (EPIC-059 Lote 6b:
    the SWH delivers `.TIF`; a file system that tells the cases apart would miss it)."""
    path = folder / name
    if path.exists():
        return path
    found = [p for p in path.parent.glob("*") if p.name.lower() == path.name.lower()]
    return found[0] if len(found) == 1 else path


def _footprint(path: Path) -> tuple[tuple[float, float], ...]:
    """By the file's grid, or by its control points (a level 1A scene, EPIC-059 Lote 6a)."""
    return position(path).footprint


class CatalogueFetch:
    def __init__(
        self,
        catalogues: Mapping[str, Catalogue],
        configs: Mapping[str, StacConfig],
        folders: Mapping[str, tuple[Path, list[LocalScene]]],
        policy: EgressPolicy,
        quarantine: Path,
        **extras: Any,
    ) -> None:
        self.catalogues, self.folders = catalogues, folders
        self.providers = {
            source_id: StacProvider(config, policy, quarantine, **extras)
            for source_id, config in configs.items()
            if source_id not in folders
        }
        unique = {p.config.capabilities.provider_id: p for p in self.providers.values()}
        gateway = {k: v for k, v in extras.items() if k == "resolver"}
        self.gateway = SourceGateway(
            policy, list(unique.values()), quarantine, Budget(1, 1), **gateway
        )
        self.notes: dict[str, Note] = {}

    def __call__(
        self, source: Source, box: Box, years: tuple[int, int] | None, cloud: float
    ) -> list[Scene]:
        """`cloud` is left to the ranking, which says why a cloudy scene is not chosen."""
        note = self._note(source.source_id)
        note.queries += 1
        when = interval(source, years)
        if when is None:
            return []
        try:
            found = self._scenes(source, box, when)
        except (Refused, ValueError, OSError, RasterioError) as error:
            note.problems.append(f"{type(error).__name__}: {error}")
            return []
        note.scenes += len(found)
        return found

    def _note(self, source_id: str) -> Note:
        if source_id not in self.notes:
            kind = "folder" if source_id in self.folders else self.catalogues[source_id].kind
            self.notes[source_id] = Note(kind)
            reason = self.catalogues[source_id].reason
            if kind == "none" and reason:
                self.notes[source_id].problems.append(f"não pesquisada: {reason}")
        return self.notes[source_id]

    def _scenes(self, source: Source, box: Box, when: str) -> list[Scene]:
        if source.source_id in self.folders:
            return self._local(source, box, when)
        provider = self.providers.get(source.source_id)
        if provider is None:
            return []
        prefixes = self.catalogues[source.source_id].id_prefixes
        found = provider.search(box, when)
        self._note(source.source_id).problems += found.problems
        return [
            self._scene(source, item)
            for item in found.items
            if item.datetime is not None
            and len(item.footprint) >= 4
            and (not prefixes or item.item_id.startswith(prefixes))
        ]

    def _scene(self, source: Source, item: StacItem) -> Scene:
        verdict = self.gateway.availability(item.offer)
        return Scene(
            item.item_id,
            source.source_id,
            str(item.datetime),
            item.cloud,
            item.footprint,
            item.offer.url,
            item.offer.size_bytes,
            verdict.state,
        )

    def _local(self, source: Source, box: Box, when: str) -> list[Scene]:
        folder, scenes = self.folders[source.source_id]
        first, last = when.split("/")
        found = []
        for local in scenes:
            day = local.datetime[:10]
            if day < first[:10] or (last != ".." and day > last[:10]):
                continue
            path = resolve(folder, local.file)
            footprint = _footprint(path)
            if not _overlaps(footprint, box):
                continue
            size = path.stat().st_size
            found.append(
                Scene(
                    local.scene_id,
                    source.source_id,
                    local.datetime,
                    local.cloud,
                    footprint,
                    str(path),
                    size,
                    "available",
                )
            )
        return found
