"""The cloud cover of the scenes of a collection that does not tell it (ADR-075 D19).

The STAC of the INPE says nothing of the clouds; the catalogue behind its Explore page says
them for the same scenes, in tens of percent. A scene is the same by its date, path and row.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SourceError
from .policy import keys

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CLOUDS = ("api_root", "collection")
# the date, the path and the row in the id of a scene of the INPE
PASS = re.compile(r"(?<!\d)(\d{8})_(\d{3})_(\d{3})(?!\d)")


@dataclass(frozen=True)
class CloudCatalogue:
    """The catalogue with the cloud cover of the same scenes (1.2.0)."""

    api_root: str
    collection: str


def parse_cloud_catalogue(value: Any) -> CloudCatalogue | None:
    if value is None:
        return None
    c = keys(value, CLOUDS, "catálogo da nuvem")
    root, collection = c["api_root"], c["collection"]
    known = isinstance(root, str) and root.startswith("https://") and not root.endswith("/")
    if not known or not isinstance(collection, str) or not NAME.match(collection):
        raise SourceError("catálogo da nuvem: api_root ou collection malformados")
    return CloudCatalogue(root, collection)


def cloud_of(value: Any) -> float | None:
    number = isinstance(value, int | float) and not isinstance(value, bool)
    return float(value) if number and 0 <= value <= 100 else None


def pass_of(item_id: str) -> tuple[str, int, int] | None:
    """The date, the path and the row in the id of a scene."""
    found = PASS.search(item_id)
    return (found[1], int(found[2]), int(found[3])) if found else None


def parse_clouds(page: Any) -> tuple[dict[tuple[str, int, int], float], int, int]:
    """One page of the cloud catalogue: the cloud of each pass, the scenes in it and in all."""
    if not isinstance(page, Mapping) or not isinstance(page.get("features"), list):
        raise SourceError("catálogo da nuvem: resposta sem features")
    found = {}
    for feature in page["features"]:
        told = feature.get("properties") if isinstance(feature, Mapping) else None
        told = told if isinstance(told, Mapping) else {}
        cloud, when = cloud_of(told.get("cloud_cover")), str(told.get("datetime") or "")[:10]
        path, row = told.get("path"), told.get("row")
        if cloud is not None and isinstance(path, int) and isinstance(row, int):
            found[when.replace("-", ""), path, row] = cloud
    matched = (page.get("context") or {}).get("matched")
    many = len(page["features"])
    return found, many, matched if isinstance(matched, int) else many
