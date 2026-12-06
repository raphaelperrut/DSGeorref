"""Fail-closed field readers of the search documents (no jsonschema at runtime)."""

import hashlib
import json
import math
import re
from collections.abc import Mapping
from typing import Any

from .errors import SearchError

ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")


def field(record: Any, key: str, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(record, Mapping) or key not in record:
        raise SearchError(f"{where}: campo obrigatório ausente: {key}")
    value = record[key]
    if isinstance(value, bool) != (kind is bool) or not isinstance(value, kind):
        raise SearchError(f"{where}: campo {key} com tipo inválido")
    return value


def text(record: Any, key: str, where: str, pattern: re.Pattern[str] | None = None) -> str:
    value: str = field(record, key, str, where)
    if pattern is not None and not pattern.match(value):
        raise SearchError(f"{where}: {key} inválido: {value!r}")
    return value


def number(
    record: Any, key: str, where: str, low: float = -math.inf, high: float = math.inf
) -> float:
    value = float(field(record, key, (int, float), where))
    if not math.isfinite(value) or not low <= value <= high:
        raise SearchError(f"{where}: {key} fora do intervalo permitido")
    return value


def positive(record: Any, key: str, where: str) -> float:
    value = number(record, key, where)
    if not value > 0:
        raise SearchError(f"{where}: {key} deve ser positivo")
    return value


def integer(record: Any, key: str, where: str, low: int) -> int:
    value: int = field(record, key, int, where)
    if value < low:
        raise SearchError(f"{where}: {key} deve ser pelo menos {low}")
    return value


def bounds(record: Any, key: str, where: str) -> tuple[float, float, float, float]:
    raw = field(record, key, list, where)
    values = [number({"v": v}, "v", where) for v in raw]
    if len(values) != 4 or not (values[0] < values[2] and values[1] < values[3]):
        raise SearchError(f"{where}: {key} deve ser xmin, ymin, xmax, ymax")
    return values[0], values[1], values[2], values[3]


def digest(document: Mapping[str, Any]) -> str:
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()
