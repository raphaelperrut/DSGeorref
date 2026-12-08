"""The ArtifactSet manifest 2.0.0 (SPEC-005 §2, §3, §32 and §33, ADR-023).

The manifest is the unit of verification of a set: who produced it, from which inputs,
every artifact with its descriptor (kind, media type, path, size, SHA-256, role,
validation profile and, for geospatial kinds, its metadata), the lineage and the
publication. Reading it checks what the document alone can tell, and refuses:
- another major (`UNSUPPORTED_MANIFEST_VERSION`; v1 stays only for reading, apart);
- a kind outside the registry or without a known profile (`ARTIFACT_KIND_UNKNOWN`);
- a media type or an extension that does not belong to the kind (`MEDIA_TYPE_MISMATCH`);
- an unsafe path (`PATH_UNSAFE`);
- repeated ids or paths, more than one PRIMARY, a geospatial kind without its metadata,
  a lineage input that names nothing in the set (`MANIFEST_INVALID`);
- a cycle among the artifacts, or the set as its own parent (`LINEAGE_CYCLE`).
The files themselves are checked by the verifier, against the descriptors.
"""

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .errors import ArtifactSetError
from .paths import safe_relative
from .registry import Kind, normalize_media

SCHEMA_VERSION = "2.0.0"
HEX64 = re.compile(r"^[a-f0-9]{64}$")
ROLES = ("PRIMARY", "SUPPORTING", "EVIDENCE", "PREVIEW", "DIAGNOSTIC", "MANIFEST")
TOP = {
    "schema_version", "artifact_set_id", "artifact_set_version", "project_id", "attempt_id",
    "producer", "created_at", "inputs", "artifacts", "lineage", "publication", "root_digest",
}  # fmt: skip
DESCRIPTOR = {
    "artifact_id", "artifact_kind", "logical_name", "relative_path", "media_type",
    "size_bytes", "sha256", "role", "validation_profile_id", "created_at", "geospatial",
    "lineage_inputs", "properties",
}  # fmt: skip
OPTIONAL = {"geospatial", "lineage_inputs", "properties"}
GEOSPATIAL = {"crs", "bbox", "shape", "resolution", "nodata", "pixel_is_area", "bands"}


@dataclass(frozen=True)
class Descriptor:
    artifact_id: str
    kind: str
    relative_path: str
    media_type: str
    size_bytes: int
    sha256: str
    role: str
    profile_id: str
    geospatial: Mapping[str, Any] | None
    lineage_inputs: tuple[str, ...]


@dataclass(frozen=True)
class Manifest:
    artifact_set_id: str
    artifact_set_version: int
    project_id: str
    artifacts: tuple[Descriptor, ...]
    inputs: tuple[tuple[str, str], ...]  # artifact id, SHA-256
    parents: tuple[str, ...]
    root_digest: str


def _invalid(message: str) -> ArtifactSetError:
    return ArtifactSetError("MANIFEST_INVALID", message)


def _uuid(value: Any, where: str) -> str:
    try:
        if not isinstance(value, str) or str(uuid.UUID(value)) != value:
            raise ValueError
    except ValueError:
        raise _invalid(f"{where}: UUID inválido") from None
    return value


def _when(value: Any, where: str) -> None:
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise _invalid(f"{where}: data-hora RFC 3339 com fuso esperada")


def _kind_of(raw: Mapping[str, Any], kinds: Mapping[str, Kind], profiles: set[str]) -> Kind:
    kind = kinds.get(raw["artifact_kind"])
    if kind is None or kind.default_profile not in profiles:
        raise ArtifactSetError(
            "ARTIFACT_KIND_UNKNOWN", f"kind sem registro ou perfil: {raw['artifact_kind']}"
        )
    if raw["validation_profile_id"] != kind.default_profile:
        raise ArtifactSetError(
            "VALIDATION_HARD_FAIL", f"perfil diferente do registrado para {kind.kind}"
        )
    media, path = normalize_media(str(raw["media_type"])), str(raw["relative_path"])
    if media not in kind.media_types or not path.lower().endswith(kind.extensions):
        raise ArtifactSetError(
            "MEDIA_TYPE_MISMATCH", f"{path}: media type ou extensão fora de {kind.kind}"
        )
    return kind


def _shaped(raw: Any, required: set[str], allowed: set[str], what: str) -> Mapping[str, Any]:
    if not isinstance(raw, Mapping) or not required <= set(raw) or not set(raw) <= allowed:
        raise _invalid(f"{what} com chaves faltando ou inesperadas")
    return raw


def _geospatial(raw: Mapping[str, Any], kind: Kind, where: str) -> Mapping[str, Any] | None:
    geo = raw.get("geospatial")
    if geo is not None and not (isinstance(geo, Mapping) and set(geo) <= GEOSPATIAL):
        raise _invalid(f"{where}: geospatial inválido")
    if kind.geospatial_required and not (
        geo and geo.get("shape") and geo.get("bands") and "crs" in geo
    ):
        raise _invalid(f"{where}: kind geoespacial sem crs, shape e bands")
    return geo


def _descriptor(raw: Any, kinds: Mapping[str, Kind], profiles: set[str]) -> Descriptor:
    raw = _shaped(raw, DESCRIPTOR - OPTIONAL, DESCRIPTOR, "descritor")
    where = f"artifacts[{raw.get('artifact_id')}]"
    kind = _kind_of(raw, kinds, profiles)
    safe_relative(raw["relative_path"])
    size, sha, role = raw["size_bytes"], raw["sha256"], raw["role"]
    if type(size) is not int or size < 0 or not isinstance(sha, str) or not HEX64.match(sha):
        raise _invalid(f"{where}: size_bytes ou sha256 inválido")
    if role not in ROLES:
        raise _invalid(f"{where}: role inválido")
    _when(raw["created_at"], where)
    geo = _geospatial(raw, kind, where)
    lineage = tuple(_uuid(v, where) for v in raw.get("lineage_inputs", []))
    return Descriptor(
        _uuid(raw["artifact_id"], where), kind.kind, raw["relative_path"],
        normalize_media(raw["media_type"]), size, sha, role, kind.default_profile, geo, lineage,
    )  # fmt: skip


def _acyclic(artifacts: tuple[Descriptor, ...], inputs: set[str]) -> None:
    by_id = {a.artifact_id: a for a in artifacts}
    for a in artifacts:
        if not set(a.lineage_inputs) <= set(by_id) | inputs:
            raise _invalid(f"{a.relative_path}: lineage_inputs nomeia o que não está no set")
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        if state.get(node) == 1:
            raise ArtifactSetError(
                "LINEAGE_CYCLE", f"ciclo de lineage em {by_id[node].relative_path}"
            )
        if state.get(node) == 2 or node not in by_id:
            return
        state[node] = 1
        for parent in by_id[node].lineage_inputs:
            visit(parent)
        state[node] = 2

    for node in by_id:
        visit(node)


def _artifacts(
    document: Mapping[str, Any], kinds: Mapping[str, Kind], profiles: set[str]
) -> tuple[Descriptor, ...]:
    artifacts = tuple(_descriptor(a, kinds, profiles) for a in document["artifacts"])
    if not artifacts or len({a.artifact_id for a in artifacts}) != len(artifacts):
        raise _invalid("o set precisa de ao menos um artifact, com ids únicos")
    if len({a.relative_path.casefold() for a in artifacts}) != len(artifacts):
        raise _invalid("caminhos repetidos no set")
    if sum(a.role == "PRIMARY" for a in artifacts) > 1:
        raise _invalid("mais de um artifact PRIMARY")
    return artifacts


def _parents(document: Mapping[str, Any], set_id: str) -> tuple[str, ...]:
    raw = document["lineage"].get("parent_artifact_set_ids", [])
    parents = tuple(_uuid(p, "parent_artifact_set_ids") for p in raw)
    if set_id in parents:
        raise ArtifactSetError("LINEAGE_CYCLE", "o set não pode ser pai de si mesmo")
    return parents


def parse_manifest(document: Any, kinds: Mapping[str, Kind], profiles: set[str]) -> Manifest:
    """The manifest, checked against the contract, the registry and the known profiles."""
    if isinstance(document, Mapping) and document.get("schema_version") != SCHEMA_VERSION:
        raise ArtifactSetError(
            "UNSUPPORTED_MANIFEST_VERSION", f"manifesto deve ser {SCHEMA_VERSION}"
        )
    document = _shaped(document, TOP - {"attempt_id"}, TOP, "manifesto")
    set_id = _uuid(document["artifact_set_id"], "artifact_set_id")
    version = document["artifact_set_version"]
    if type(version) is not int or version < 1:
        raise _invalid("artifact_set_version deve ser inteiro ≥ 1")
    _when(document["created_at"], "created_at")
    inputs = tuple((_uuid(i["artifact_id"], "inputs"), i["sha256"]) for i in document["inputs"])
    artifacts = _artifacts(document, kinds, profiles)
    _acyclic(artifacts, {i for i, _ in inputs})
    if document["publication"].get("status") != "PUBLISHED":
        raise _invalid("publication.status deve ser PUBLISHED")
    if not isinstance(document["root_digest"], str) or not HEX64.match(document["root_digest"]):
        raise _invalid("root_digest inválido")
    return Manifest(
        set_id, version, _uuid(document["project_id"], "project_id"), artifacts, inputs,
        _parents(document, set_id), document["root_digest"],
    )  # fmt: skip
