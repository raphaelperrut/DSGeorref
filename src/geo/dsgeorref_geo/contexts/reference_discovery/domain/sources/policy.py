"""Egress policy of the source gateway (EPIC-027 Lote 1, REQ-SRC-001, ADR-047, D2, D5).

`offline` (the default) reaches nothing; `restricted` only the hosts that the allowed
providers declare for each capability; `connected` any public host, still only for
allowed providers. Internal networks are never reachable, except the trusted networks the
policy lists explicitly (empty by default), for a local mirror. Every request obeys the
time, byte and redirect limits and the allowed content types. Fail closed on anything
outside the contract.
"""

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SourceError

POLICY_VERSION = "1.0.0"
MODES = ("offline", "restricted", "connected")
KEYS = (
    "schema_version",
    "policy_id",
    "mode",
    "allowed_providers",
    "limits",
    "allowed_content_types",
    "trusted_networks",
)
LIMIT_KEYS = ("connect_timeout_s", "total_timeout_s", "max_bytes", "max_redirects")
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")
MEDIA = re.compile(r"^[a-z]+/[A-Za-z0-9.+-]+$")
Network = ipaddress.IPv4Network | ipaddress.IPv6Network


@dataclass(frozen=True)
class Limits:
    connect_timeout_s: float
    total_timeout_s: float
    max_bytes: int
    max_redirects: int


@dataclass(frozen=True)
class EgressPolicy:
    policy_id: str
    mode: str
    allowed_providers: frozenset[str]
    limits: Limits
    content_types: frozenset[str]
    trusted_networks: tuple[Network, ...]


def keys(record: Any, expected: tuple[str, ...], where: str) -> Mapping[str, Any]:
    if not isinstance(record, Mapping) or set(record) != set(expected):
        raise SourceError(f"{where}: chaves devem ser exatamente {', '.join(expected)}")
    return record


def _number(record: Mapping[str, Any], key: str, where: str, top: float) -> float:
    value = record[key]
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= top:
        raise SourceError(f"{where}: {key} deve estar em (0, {top}]")
    return float(value)


def _integer(record: Mapping[str, Any], key: str, where: str, low: int, top: int | None) -> int:
    value = record[key]
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < low
        or (top is not None and value > top)
    ):
        raise SourceError(f"{where}: {key} fora dos limites")
    return value


def _limits(record: Any) -> Limits:
    w = "política de saída.limits"
    limits = keys(record, LIMIT_KEYS, w)
    return Limits(
        _number(limits, "connect_timeout_s", w, 60),
        _number(limits, "total_timeout_s", w, 21600),
        _integer(limits, "max_bytes", w, 1, None),
        _integer(limits, "max_redirects", w, 0, 10),
    )


def _strings(
    record: Mapping[str, Any], key: str, where: str, pattern: re.Pattern[str]
) -> frozenset[str]:
    values = record[key]
    if not isinstance(values, list) or not all(
        isinstance(v, str) and pattern.match(v) for v in values
    ):
        raise SourceError(f"{where}: {key} inválido")
    if len(set(values)) != len(values):
        raise SourceError(f"{where}: {key} repetido")
    return frozenset(values)


def _networks(record: Mapping[str, Any], where: str) -> tuple[Network, ...]:
    values = record["trusted_networks"]
    if not isinstance(values, list):
        raise SourceError(f"{where}: trusted_networks deve ser uma lista")
    try:
        return tuple(ipaddress.ip_network(v, strict=True) for v in values)
    except (TypeError, ValueError) as error:
        raise SourceError(f"{where}: rede confiável inválida: {error}") from error


def parse_policy(document: Any) -> EgressPolicy:
    w = "política de saída"
    top = keys(document, KEYS, w)
    if top["schema_version"] != POLICY_VERSION:
        raise SourceError(f"{w}: schema_version deve ser {POLICY_VERSION}")
    if top["mode"] not in MODES:
        raise SourceError(f"{w}: mode deve ser offline, restricted ou connected")
    if not isinstance(top["policy_id"], str) or not ID.match(top["policy_id"]):
        raise SourceError(f"{w}: policy_id inválido")
    types = _strings(top, "allowed_content_types", w, MEDIA)
    if not types:
        raise SourceError(f"{w}: allowed_content_types não pode ser vazio")
    return EgressPolicy(
        policy_id=top["policy_id"],
        mode=top["mode"],
        allowed_providers=_strings(top, "allowed_providers", w, ID),
        limits=_limits(top["limits"]),
        content_types=types,
        trusted_networks=_networks(top, w),
    )
