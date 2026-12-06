"""Small fail-closed readers shared by the provenance model (BC-013, EPIC-026)."""

import re
from collections.abc import Mapping
from typing import Any


class ProvenanceError(ValueError):
    """A provenance document or a lineage that breaks the contract (fail closed)."""


HEX64 = re.compile(r"^[a-f0-9]{64}$")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SEMVER = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
NAME = re.compile(r"^(?!/)(?!.*(^|/)\.\.(/|$))[A-Za-z0-9._/@-]{1,255}$")
MEDIA = re.compile(r"^[a-z]+/[A-Za-z0-9.+-]+(;.*)?$")


def keys(record: Any, expected: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping) or set(record) != set(expected):
        raise ProvenanceError(f"{where}: chaves devem ser exatamente {', '.join(expected)}")
    return record


def text(
    record: Mapping[str, Any], key: str, where: str, pattern: re.Pattern[str] | None = None
) -> str:
    value = record[key]
    if not isinstance(value, str) or not value.strip() or (pattern and not pattern.match(value)):
        raise ProvenanceError(f"{where}: {key} ausente ou inválido")
    return value


def choice(record: Mapping[str, Any], key: str, options: tuple[str, ...], where: str) -> str:
    if record[key] not in options:
        raise ProvenanceError(f"{where}: {key} deve ser {', '.join(options)}")
    return str(record[key])


def listed(record: Mapping[str, Any], key: str, where: str, minimum: int = 0) -> list[Any]:
    value = record[key]
    if not isinstance(value, list) or len(value) < minimum:
        raise ProvenanceError(f"{where}: {key} deve ser uma lista com ao menos {minimum} item(ns)")
    return value
