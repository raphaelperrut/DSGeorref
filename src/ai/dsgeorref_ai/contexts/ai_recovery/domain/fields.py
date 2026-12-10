"""Fail-closed readers for the BC-009 documents (no jsonschema at runtime): every document
has exactly the keys its contract lists, and every value has the declared type."""

import re
from collections.abc import Mapping
from typing import Any

SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
IDENT = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")


class RecoveryError(ValueError):
    """A BC-009 document that does not fit its contract; nothing is used from it."""


def exact(record: Any, keys: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping):
        raise RecoveryError(f"{where}: deve ser um objeto")
    missing = [k for k in keys if k not in record]
    extra = sorted(k for k in record if k not in keys)
    if missing:
        raise RecoveryError(f"{where}: campo obrigatório ausente: {missing[0]}")
    if extra:
        raise RecoveryError(f"{where}: campo desconhecido: {extra[0]}")
    return record


def field(record: Mapping[str, Any], key: str, kind: type, where: str) -> Any:
    value = record[key]
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise RecoveryError(f"{where}: campo {key} com tipo inválido")
    return value


def text(record: Mapping[str, Any], key: str, where: str, pattern: re.Pattern[str]) -> str:
    value: str = field(record, key, str, where)
    if not pattern.match(value):
        raise RecoveryError(f"{where}: {key} fora do formato")
    return value


def prose(record: Mapping[str, Any], key: str, where: str) -> str:
    value: str = field(record, key, str, where)
    if not value.strip():
        raise RecoveryError(f"{where}: {key} vazio")
    return value


def choice(record: Mapping[str, Any], key: str, where: str, allowed: tuple[str, ...]) -> str:
    value: str = field(record, key, str, where)
    if value not in allowed:
        raise RecoveryError(f"{where}: {key} deve ser {', '.join(allowed)}")
    return value


def entries(record: Mapping[str, Any], key: str, where: str) -> list[Any]:
    value: list[Any] = field(record, key, list, where)
    return value


def unique(values: list[str], what: str, where: str) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise RecoveryError(f"{where}: {what} repetido: {value}")
        seen.add(value)
