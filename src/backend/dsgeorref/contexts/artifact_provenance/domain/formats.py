"""The formats the system leaves on disk, and what may still be opened (EPIC-105, ADR-026,
ADR-088, REQ-SCM-001).

The format registry (`format-registry` 1.0.0) is the one list of them: where each file is, its
schema, the version written today and the versions read. A document is judged by its format and
version:
- `readable`: a version in the list;
- `newer`: same major, made by a later version of the system: what it adds is not known here, so
  it may be shown, with a notice, and nothing is written from it;
- `refused`: another major, a version that is not one, or an old one no longer in the list.

A release freezes the versions it wrote: a version in the list of a release never leaves the
versions read, so a lot made by it keeps opening.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

REGISTRY_VERSION = "1.0.0"
PLACES = ("lot", "server", "source")
KINDS = ("configuration", "record", "governance")
READABLE, NEWER, REFUSED = "readable", "newer", "refused"
SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
FORMAT_KEYS = {
    *("format", "place", "files", "schema", "writer", "reads", "readers", "opened_by_screens"),
}


class RegistryError(ValueError):
    """The registry contradicts itself or is of another form."""


@dataclass(frozen=True)
class Format:
    name: str
    place: str  # lot (its output folder), server (its folder) or source (beside the images)
    files: tuple[str, ...]
    schema: str
    writes: str
    writer: str  # module:CONSTANT
    reads: tuple[str, ...]
    readers: tuple[str, ...]
    screens: bool

    def standing(self, version: object) -> str:
        if version in self.reads:
            return READABLE
        found, mine = _numbers(version), _numbers(self.writes)
        if found is None or mine is None or found[0] != mine[0]:
            return REFUSED
        return NEWER if found > mine else REFUSED


@dataclass(frozen=True)
class FormatRegistry:
    formats: Mapping[str, Format]
    releases: Mapping[str, Mapping[str, str]]  # release -> format -> version it wrote
    others: Mapping[str, str]  # schema -> why it is not in the list

    def standing(self, name: str, version: object) -> str:
        """`readable`, `newer` or `refused`; a format that is not in the list is refused."""
        known = self.formats.get(name)
        return REFUSED if known is None else known.standing(version)


def _numbers(version: object) -> tuple[int, int, int] | None:
    found = SEMVER.fullmatch(version) if isinstance(version, str) else None
    return None if found is None else (int(found[1]), int(found[2]), int(found[3]))


def _format(raw: Mapping[str, Any]) -> Format:
    if set(raw) != FORMAT_KEYS or set(raw["writer"]) != {"version", "constant"}:
        raise RegistryError(f"formato com chaves inválidas: {raw.get('format')}")
    found = Format(
        raw["format"], raw["place"], tuple(raw["files"]), raw["schema"],
        raw["writer"]["version"], raw["writer"]["constant"], tuple(raw["reads"]),
        tuple(raw["readers"]), raw["opened_by_screens"],
    )  # fmt: skip
    numbers = [_numbers(v) for v in found.reads]
    if found.place not in PLACES or not found.files or None in numbers:
        raise RegistryError(f"{found.name}: lugar, arquivos ou versões inválidos")
    if numbers != sorted(set(numbers), key=lambda n: n or (0, 0, 0)):
        raise RegistryError(f"{found.name}: versões lidas repetidas ou fora de ordem")
    if found.writes not in found.reads:
        raise RegistryError(f"{found.name}: grava {found.writes} e não lê essa versão")
    return found


def _unique(names: Sequence[str], what: str) -> None:
    if repeated := sorted({n for n in names if names.count(n) > 1}):
        raise RegistryError(f"{what} repetido: {', '.join(repeated)}")


def _kept(formats: Mapping[str, Format], releases: Mapping[str, Mapping[str, str]]) -> None:
    for release, wrote in releases.items():
        for name, version in wrote.items():
            if name not in formats or version not in formats[name].reads:
                raise RegistryError(f"{name} {version}, gravado na {release}, deixou de ser lido")


def parse_registry(document: Mapping[str, Any]) -> FormatRegistry:
    """The registry, refused when a version a release wrote is no longer read."""
    if set(document) != {"schema_version", "formats", "releases", "others"}:
        raise RegistryError("registro de formatos com chaves inválidas")
    if document["schema_version"] != REGISTRY_VERSION:
        raise RegistryError(f"schema_version deve ser {REGISTRY_VERSION}")
    formats = [_format(raw) for raw in document["formats"]]
    others = [(raw["schema"], raw["kind"]) for raw in document["others"]]
    _unique([f.name for f in formats], "formato")
    _unique([*(f.schema for f in formats), *(schema for schema, _ in others)], "schema")
    if wrong := sorted({kind for _, kind in others} - set(KINDS)):
        raise RegistryError(f"motivo desconhecido: {', '.join(wrong)}")
    found = {f.name: f for f in formats}
    _unique([raw["release"] for raw in document["releases"]], "versão do sistema")
    releases = {raw["release"]: dict(raw["wrote"]) for raw in document["releases"]}
    _kept(found, releases)
    return FormatRegistry(found, releases, dict(others))
