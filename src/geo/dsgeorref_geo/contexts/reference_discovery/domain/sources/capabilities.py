"""Provider capabilities and asset classes (EPIC-027 Lote 1, REQ-SRC-002, ADR-047, D3).

A provider offers only search, metadata and download, each with the hosts it uses; there
is no purchase, order or billing capability, and a document that declares one is refused.
Every asset class states its cost, the authorization it needs, its licence and whether it
may be redistributed. Fail closed on anything outside the contract.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import SourceError
from .policy import ID, keys

CAPABILITIES_VERSION = "1.0.0"
KEYS = (
    "schema_version",
    "provider_id",
    "provider_version",
    "name",
    "capabilities",
    "asset_classes",
    "terms_reviewed_at",
)
CAPABILITIES = ("search", "metadata", "download")
CLASS_KEYS = ("class_id", "cost", "authorization", "license", "redistribution")
COSTS = ("free", "paid", "unknown")
AUTHORIZATIONS = ("none", "account", "agreement")
REDISTRIBUTION = ("allowed", "forbidden", "unknown")
HOST = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


@dataclass(frozen=True)
class AssetClass:
    class_id: str
    cost: str
    authorization: str
    license_id: str | None
    redistribution: str


@dataclass(frozen=True)
class ProviderCapabilities:
    provider_id: str
    provider_version: str
    hosts: Mapping[str, frozenset[str] | None]  # capability -> hosts, None when not offered
    classes: Mapping[str, AssetClass]


def _choice(record: Mapping[str, Any], key: str, options: tuple[str, ...], where: str) -> str:
    if record[key] not in options:
        raise SourceError(f"{where}: {key} deve ser {', '.join(options)}")
    return str(record[key])


def _hosts(record: Any, where: str) -> frozenset[str] | None:
    if record is None:
        return None
    hosts = keys(record, ("hosts",), where)["hosts"]
    if (
        not isinstance(hosts, list)
        or not hosts
        or not all(isinstance(h, str) and HOST.match(h) for h in hosts)
    ):
        raise SourceError(f"{where}: hosts deve listar nomes DNS em minúsculas")
    return frozenset(hosts)


def _license(record: Any, where: str) -> str | None:
    if record is None:
        return None
    license_ = keys(record, ("id", "url"), f"{where}.license")
    if not isinstance(license_["url"], str) or not license_["url"].startswith("https://"):
        raise SourceError(f"{where}.license: url deve ser https")
    if not isinstance(license_["id"], str) or not license_["id"]:
        raise SourceError(f"{where}.license: id ausente")
    return license_["id"]


def _class(record: Any, where: str) -> AssetClass:
    c = keys(record, CLASS_KEYS, where)
    if not isinstance(c["class_id"], str) or not ID.match(c["class_id"]):
        raise SourceError(f"{where}: class_id inválido")
    return AssetClass(
        c["class_id"],
        _choice(c, "cost", COSTS, where),
        _choice(c, "authorization", AUTHORIZATIONS, where),
        _license(c["license"], where),
        _choice(c, "redistribution", REDISTRIBUTION, where),
    )


def _identity(top: Mapping[str, Any], where: str) -> None:
    for key, pattern in (
        ("provider_id", ID),
        ("provider_version", VERSION),
        ("terms_reviewed_at", DATE),
    ):
        if not isinstance(top[key], str) or not pattern.match(top[key]):
            raise SourceError(f"{where}: {key} inválido")
    if not isinstance(top["name"], str) or not top["name"].strip():
        raise SourceError(f"{where}: name ausente")


def _classes(top: Mapping[str, Any], where: str) -> list[AssetClass]:
    if not isinstance(top["asset_classes"], list) or not top["asset_classes"]:
        raise SourceError(f"{where}: asset_classes deve listar ao menos uma classe")
    classes = [_class(c, f"{where}.asset_classes") for c in top["asset_classes"]]
    if len({c.class_id for c in classes}) != len(classes):
        raise SourceError(f"{where}: class_id repetido")
    return classes


def parse_capabilities(document: Any) -> ProviderCapabilities:
    w = "capacidades do provider"
    top = keys(document, KEYS, w)
    if top["schema_version"] != CAPABILITIES_VERSION:
        raise SourceError(f"{w}: schema_version deve ser {CAPABILITIES_VERSION}")
    capabilities = keys(top["capabilities"], CAPABILITIES, f"{w}.capabilities")  # no purchase
    _identity(top, w)
    classes = _classes(top, w)
    return ProviderCapabilities(
        provider_id=top["provider_id"],
        provider_version=top["provider_version"],
        hosts={k: _hosts(capabilities[k], f"{w}.capabilities.{k}") for k in CAPABILITIES},
        classes={c.class_id: c for c in classes},
    )
