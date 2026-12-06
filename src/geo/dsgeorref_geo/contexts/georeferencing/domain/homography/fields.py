"""Fail-closed field readers shared by the georeferencing documents (no jsonschema at runtime)."""

import math
from collections.abc import Mapping
from typing import Any

from .errors import GeoreferencingError


def section(record: Any, key: str, where: str) -> Mapping[str, Any]:
    value: Mapping[str, Any] = field(record, key, Mapping, where)
    return value


def field(record: Any, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(record, Mapping) or key not in record:
        raise GeoreferencingError(f"{where}: campo obrigatório ausente: {key}")
    value = record[key]
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise GeoreferencingError(f"{where}: campo {key} com tipo inválido")
    return value


def number(
    record: Any, key: str, where: str, low: float, high: float, *, open_low: bool = False
) -> float:
    value = float(field(record, key, (int, float), where))
    if not math.isfinite(value) or value < low or value > high or (open_low and value == low):
        raise GeoreferencingError(f"{where}: {key} fora do intervalo permitido")
    return value


def integer(record: Any, key: str, where: str, low: int, high: int = 2**31 - 1) -> int:
    value: int = field(record, key, int, where)
    if not low <= value <= high:
        raise GeoreferencingError(f"{where}: {key} fora do intervalo permitido")
    return value


def choice(record: Any, key: str, where: str, allowed: tuple[str, ...]) -> str:
    value: str = field(record, key, str, where)
    if value not in allowed:
        raise GeoreferencingError(f"{where}: {key} deve ser {', '.join(allowed)}")
    return value


def optional(record: Any, key: str, where: str) -> Mapping[str, Any] | None:
    if not isinstance(record, Mapping) or key not in record:
        raise GeoreferencingError(f"{where}: campo obrigatório ausente: {key}")
    return None if record[key] is None else section(record, key, where)
