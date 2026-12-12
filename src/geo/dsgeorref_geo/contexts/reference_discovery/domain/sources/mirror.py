"""A local mirror: a provider's data already held in a folder (EPIC-058 Lote 2, D1).

`local-mirror.schema.json` 1.0.0 is the index of one asset class kept on disk, such as
the whole FathomDEM in `E:\\fathom`: the provider's capabilities (1.1.0, with the rights
record and the encoding), the class, the CRS of the tiles and, per tile, its path
relative to the folder, its bounds, size and SHA-256. It is written once by
`ops source-index` and lives in the folder itself, never in the repository. Reading
never touches the network: the egress policy does not apply, but the rights still do
(`held`), and every tile is checked against its SHA-256 before use.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .capabilities import ProviderCapabilities, parse_capabilities
from .errors import SourceError
from .policy import ID, keys

MIRROR_VERSION = "1.0.0"
KEYS = ("schema_version", "created_at", "capabilities", "class_id", "crs", "tiles")
TILE_KEYS = ("tile_id", "path", "bounds", "size_bytes", "sha256")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")
Bounds = tuple[float, float, float, float]  # left, bottom, right, top in the mirror's CRS


@dataclass(frozen=True)
class Tile:
    tile_id: str
    path: str  # relative to the mirror folder, with forward slashes
    bounds: Bounds
    size_bytes: int
    sha256: str

    def document(self) -> dict[str, Any]:
        return {
            "tile_id": self.tile_id,
            "path": self.path,
            "bounds": list(self.bounds),
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class LocalMirror:
    capabilities: ProviderCapabilities
    class_id: str
    crs: str
    tiles: tuple[Tile, ...]

    def covering(self, bounds: Bounds) -> list[Tile]:
        """The tiles that intersect `bounds` (in the mirror's CRS), in index order."""
        left, bottom, right, top = bounds
        return [
            t
            for t in self.tiles
            if t.bounds[0] < right
            and left < t.bounds[2]
            and t.bounds[1] < top
            and bottom < t.bounds[3]
        ]


def _bounds(value: Any, where: str) -> Bounds:
    numbers = isinstance(value, list) and len(value) == 4
    numbers = numbers and all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)
    if not numbers or not (value[0] < value[2] and value[1] < value[3]):
        raise SourceError(f"{where}: bounds deve ser [esquerda, baixo, direita, cima]")
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def _relative(path: Any) -> bool:
    if not isinstance(path, str) or not path or "\\" in path or path.startswith("/"):
        return False
    return ".." not in path.split("/") and ":" not in path


def _tile(record: Any, where: str) -> Tile:
    t = keys(record, TILE_KEYS, where)
    size = t["size_bytes"]
    checks = (
        isinstance(t["tile_id"], str) and bool(t["tile_id"].strip()),
        _relative(t["path"]),
        isinstance(size, int) and not isinstance(size, bool) and size > 0,
        isinstance(t["sha256"], str) and bool(HEX64.match(t["sha256"])),
    )
    if not all(checks):
        raise SourceError(f"{where}: tile malformado")
    return Tile(t["tile_id"], t["path"], _bounds(t["bounds"], where), size, t["sha256"])


def _header(top: Mapping[str, Any], capabilities: ProviderCapabilities, where: str) -> None:
    if top["schema_version"] != MIRROR_VERSION:
        raise SourceError(f"{where}: schema_version deve ser {MIRROR_VERSION}")
    if not isinstance(top["created_at"], str) or not top["created_at"]:
        raise SourceError(f"{where}: created_at ausente")
    class_id = top["class_id"]
    if not isinstance(class_id, str) or not ID.match(class_id):
        raise SourceError(f"{where}: class_id inválido")
    if class_id not in capabilities.classes:
        raise SourceError(f"{where}: classe {class_id} não declarada nas capacidades")
    if not isinstance(top["crs"], str) or not EPSG.match(top["crs"]):
        raise SourceError(f"{where}: crs deve ser EPSG:<código>")


def parse_mirror(document: Any) -> LocalMirror:
    w = "espelho local"
    top: Mapping[str, Any] = keys(document, KEYS, w)
    if top["schema_version"] != MIRROR_VERSION:
        raise SourceError(f"{w}: schema_version deve ser {MIRROR_VERSION}")
    capabilities = parse_capabilities(top["capabilities"])
    _header(top, capabilities, w)
    if not isinstance(top["tiles"], list) or not top["tiles"]:
        raise SourceError(f"{w}: tiles deve listar ao menos um tile")
    tiles = tuple(_tile(t, f"{w}.tiles") for t in top["tiles"])
    ids, paths = {t.tile_id for t in tiles}, {t.path for t in tiles}
    if len(ids) != len(tiles) or len(paths) != len(tiles):
        raise SourceError(f"{w}: tile_id ou path repetido")
    return LocalMirror(capabilities, top["class_id"], top["crs"], tiles)
