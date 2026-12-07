"""Fail-closed readers of the BC-004 catalogs (EPIC-029 Lote 1)."""

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any


class PlanError(ValueError):
    """A catalog or plan that breaks its contract; nothing is planned from it."""


IDENT = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
OWNER = re.compile(r"^BC-[0-9]{3}$")


def digest(document: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON (sorted keys, no spaces, ASCII)."""
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def keys(record: Any, required: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping) or set(record) != set(required):
        raise PlanError(f"{where}: chaves devem ser exatamente {', '.join(required)}")
    return record


def text(record: Mapping[str, Any], key: str, where: str, pattern: re.Pattern[str]) -> str:
    value = record[key]
    if not isinstance(value, str) or not pattern.match(value):
        raise PlanError(f"{where}: {key} inválido")
    return value


def prose(record: Mapping[str, Any], key: str, where: str) -> str:
    value = record[key]
    if not isinstance(value, str) or not value.strip():
        raise PlanError(f"{where}: {key} não pode ser vazio")
    return value


def names(
    record: Mapping[str, Any], key: str, where: str, allowed: tuple[str, ...]
) -> tuple[str, ...]:
    """A list of distinct names from a closed vocabulary, kept in its order."""
    value = record[key]
    if not isinstance(value, list) or any(v not in allowed for v in value):
        raise PlanError(f"{where}: {key} usa só {', '.join(allowed)}")
    if len(set(value)) != len(value):
        raise PlanError(f"{where}: {key} repetido")
    return tuple(value)


def version(record: Mapping[str, Any], expected: str, where: str) -> None:
    if record.get("schema_version") != expected:
        raise PlanError(f"{where}: schema_version deve ser {expected}")
