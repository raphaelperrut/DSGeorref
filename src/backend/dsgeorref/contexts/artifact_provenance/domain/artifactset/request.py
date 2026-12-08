"""The publication request of an ArtifactSet (EPIC-046 Lote 2, SPEC-005 §31 and §32).

What a producer asks the publisher to make public: the project, the version of the set,
the producer, the inputs (by artifact id and SHA-256), the lineage, and each artifact
with the file it comes from, where it goes in the set, its kind, media type, role,
optional declared geospatial metadata, lineage inputs and properties. A lineage input
names either an input (its artifact id) or another artifact of the request (its logical
name). The publisher, not the producer, gives the ids, sizes, SHA-256, dates and digests;
nothing here is trusted beyond what the contract allows.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import ArtifactSetError
from .manifest import GEOSPATIAL, ROLES
from .paths import safe_relative
from .registry import Kind, normalize_media

REQUEST_VERSION = "1.0.0"
TOP = {
    "schema_version",
    "project_id",
    "artifact_set_version",
    "producer",
    "inputs",
    "lineage",
    "artifacts",
}
ITEM = {
    "source",
    "relative_path",
    "artifact_kind",
    "logical_name",
    "media_type",
    "role",
    "geospatial",
    "lineage_inputs",
    "properties",
}
REQUIRED = ITEM - {"geospatial", "lineage_inputs", "properties"}
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")


@dataclass(frozen=True)
class Item:
    source: str
    relative_path: str
    kind: str
    logical_name: str
    media_type: str
    role: str
    geospatial: Mapping[str, Any] | None
    lineage_inputs: tuple[str, ...]
    properties: Mapping[str, Any]


@dataclass(frozen=True)
class Request:
    project_id: str
    version: int
    producer: Mapping[str, Any]
    inputs: tuple[Mapping[str, str], ...]
    lineage: Mapping[str, Any]
    items: tuple[Item, ...]


def _invalid(message: str) -> ArtifactSetError:
    return ArtifactSetError("MANIFEST_INVALID", f"pedido de publicação: {message}")


def _item(raw: Any, kinds: Mapping[str, Kind]) -> Item:
    if not isinstance(raw, Mapping) or not set(raw) >= REQUIRED or not set(raw) <= ITEM:
        raise _invalid("artifact com chaves faltando ou inesperadas")
    if raw["artifact_kind"] not in kinds:
        raise ArtifactSetError(
            "ARTIFACT_KIND_UNKNOWN", f"kind sem registro: {raw['artifact_kind']}"
        )
    safe_relative(raw["source"])
    safe_relative(raw["relative_path"])
    if not NAME.match(str(raw["logical_name"])) or raw["role"] not in ROLES:
        raise _invalid(f"{raw['relative_path']}: logical_name ou role inválido")
    geo = raw.get("geospatial")
    if geo is not None and not (isinstance(geo, Mapping) and set(geo) <= GEOSPATIAL):
        raise _invalid(f"{raw['relative_path']}: geospatial inválido")
    lineage, properties = raw.get("lineage_inputs", []), raw.get("properties", {})
    if not isinstance(lineage, list) or not isinstance(properties, Mapping):
        raise _invalid(f"{raw['relative_path']}: lineage_inputs ou properties inválido")
    return Item(
        raw["source"], raw["relative_path"], raw["artifact_kind"], raw["logical_name"],
        normalize_media(str(raw["media_type"])), raw["role"], geo, tuple(map(str, lineage)),
        properties,
    )  # fmt: skip


def parse_request(document: Any, kinds: Mapping[str, Kind]) -> Request:
    if not isinstance(document, Mapping) or document.get("schema_version") != REQUEST_VERSION:
        raise _invalid(f"schema_version deve ser {REQUEST_VERSION}")
    if set(document) != TOP:
        raise _invalid("chaves faltando ou inesperadas")
    version = document["artifact_set_version"]
    if type(version) is not int or version < 1:
        raise _invalid("artifact_set_version deve ser inteiro ≥ 1")
    items = tuple(_item(a, kinds) for a in document["artifacts"])
    if not items or len({i.logical_name for i in items}) != len(items):
        raise _invalid("ao menos um artifact, com logical_name únicos")
    inputs = tuple(dict(i) for i in document["inputs"])
    return Request(
        str(document["project_id"]), version, dict(document["producer"]), inputs,
        dict(document["lineage"]), items,
    )  # fmt: skip
