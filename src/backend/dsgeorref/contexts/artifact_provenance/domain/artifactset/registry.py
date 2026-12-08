"""The Artifact Kind Registry and the validation profiles (SPEC-005 §29 and §31).

The registry is the allowlist of kinds: each with the media types and extensions it may
have, whether it must describe its geospatial metadata, and its default validation
profile. A profile is versioned and immutable and lists validators, each HARD or SOFT.
A kind outside the registry, or one whose profile is not known, is refused: nothing is
published or accepted without a profile to check it against.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import ArtifactSetError

REGISTRY_VERSION, PROFILE_SCHEMA = "1.0.0", "1.0.0"
KIND_KEYS = {"kind", "media_types", "extensions", "geospatial_required", "default_profile"}


@dataclass(frozen=True)
class Kind:
    kind: str
    media_types: tuple[str, ...]
    extensions: tuple[str, ...]
    geospatial_required: bool
    default_profile: str


@dataclass(frozen=True)
class Validator:
    validator_id: str
    severity: str  # HARD or SOFT
    parameters: Mapping[str, Any]


@dataclass(frozen=True)
class Profile:
    profile_id: str
    profile_version: str
    artifact_kind: str
    validators: tuple[Validator, ...]


def normalize_media(media: str) -> str:
    """Media type with parameters normalized: lower case type, `; ` between parameters."""
    parts = [p.strip() for p in media.split(";")]
    return "; ".join([parts[0].lower(), *(p for p in parts[1:] if p)])


def parse_registry(document: Any) -> dict[str, Kind]:
    if not isinstance(document, Mapping) or document.get("schema_version") != REGISTRY_VERSION:
        raise ArtifactSetError("MANIFEST_INVALID", "registry de kinds fora da versão 1.0.0")
    kinds: dict[str, Kind] = {}
    for raw in document.get("kinds", []):
        if not isinstance(raw, Mapping) or set(raw) != KIND_KEYS or raw["kind"] in kinds:
            raise ArtifactSetError("MANIFEST_INVALID", "registry de kinds inválido")
        kinds[raw["kind"]] = Kind(
            raw["kind"],
            tuple(normalize_media(m) for m in raw["media_types"]),
            tuple(raw["extensions"]),
            bool(raw["geospatial_required"]),
            raw["default_profile"],
        )
    if not kinds:
        raise ArtifactSetError("MANIFEST_INVALID", "registry de kinds vazio")
    return kinds


def parse_profile(document: Any, kinds: Mapping[str, Kind]) -> Profile:
    where = "perfil de validação"
    if not isinstance(document, Mapping) or document.get("schema_version") != PROFILE_SCHEMA:
        raise ArtifactSetError("MANIFEST_INVALID", f"{where} fora da versão {PROFILE_SCHEMA}")
    kind = str(document.get("artifact_kind"))
    if kind not in kinds or kinds[kind].default_profile != document.get("profile_id"):
        raise ArtifactSetError("MANIFEST_INVALID", f"{where}: kind e profile_id não combinam")
    validators = []
    for raw in document.get("validators", []):
        if not isinstance(raw, Mapping) or raw.get("severity") not in ("HARD", "SOFT"):
            raise ArtifactSetError("MANIFEST_INVALID", f"{where}: validador inválido")
        validators.append(Validator(raw["validator_id"], raw["severity"], raw["parameters"]))
    if not validators:
        raise ArtifactSetError("MANIFEST_INVALID", f"{where}: sem validadores")
    return Profile(document["profile_id"], document["profile_version"], kind, tuple(validators))
