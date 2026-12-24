"""Which URLs and addresses the gateway may reach (EPIC-027 Lote 2, REQ-SRC-001).

An address is public only if every view of it is: not private, loopback, link-local
(169.254.169.254, the cloud metadata service, included), multicast, reserved,
unspecified or otherwise non-global, and the same for the IPv4 address an IPv6 address
carries (IPv4-mapped, 6to4, Teredo, NAT64). The policy's trusted networks are the only
exception, for a local mirror (D5): there, and only there, plain http and an explicit
port are accepted. A URL never carries credentials.
"""

import http.client
import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from ...domain.sources import STATES, EgressPolicy, SourceError

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
# Every reason the gateway refuses (closed; the BC-012 failure taxonomy maps each one): the
# availability states that block a download, then what can go wrong while fetching.
FETCH_REFUSALS = (
    "address_blocked",
    "budget_exhausted",
    "checksum_mismatch",
    "crs_blocked",
    "encoding_blocked",
    "http_error",
    "network_error",
    "redirect_blocked",
    "timeout",
    "too_large",
    "too_many_redirects",
)
REFUSALS = tuple(dict.fromkeys((*(s for s in STATES if s != "available"), *FETCH_REFUSALS)))


class Refused(SourceError):
    """The gateway refused a request; `code` (one of REFUSALS) says why, the message how."""

    def __init__(self, code: str, message: str) -> None:
        if code not in REFUSALS:
            raise ValueError(f"código de recusa desconhecido: {code}")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.audit: list[dict[str, object]] = []


class Paused(Refused):
    """The time of a pace is over (pieces.py); what arrived stays for the next call."""


class NoPieces(Refused):
    """The server does not serve parts of this file: it has to be fetched whole."""


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    path: str  # path and query, as sent


def _embedded(address: ipaddress.IPv6Address) -> list[Address]:
    found: list[Address] = []
    if address.ipv4_mapped:
        found.append(address.ipv4_mapped)
    if address.sixtofour:
        found.append(address.sixtofour)
    if address.teredo:
        found.extend(address.teredo)
    if any(address in net for net in NAT64):
        found.append(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
    return found


def _not_public(address: Address) -> bool:
    return (
        not address.is_global
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or address.is_loopback
        or address.is_link_local
        or address.is_private
    )


def is_public(address: Address) -> bool:
    views = [address, *(_embedded(address) if isinstance(address, ipaddress.IPv6Address) else [])]
    return not any(_not_public(v) for v in views)


def trusted(address: Address, policy: EgressPolicy) -> bool:
    return any(address.version == net.version and address in net for net in policy.trusted_networks)


def check_addresses(addresses: Iterable[str], policy: EgressPolicy) -> list[Address]:
    """Every resolved address must be public or trusted: one bad answer refuses all."""
    parsed = [ipaddress.ip_address(a.split("%")[0]) for a in addresses]
    if not parsed:
        raise Refused("address_blocked", "o nome não resolveu para nenhum endereço")
    for address in parsed:
        if not (is_public(address) or trusted(address, policy)):
            raise Refused("address_blocked", f"endereço não público: {address}")
    return parsed


def _parts(url: str) -> tuple[str, str, int | None, str]:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise Refused("host_not_allowed", "URL malformada") from error
    if parts.scheme not in ("https", "http"):
        raise Refused("host_not_allowed", f"esquema {parts.scheme or 'ausente'} não permitido")
    if parts.username is not None or parts.password is not None:
        raise Refused("host_not_allowed", "credenciais na URL")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return parts.scheme, (parts.hostname or "").lower().rstrip("."), port, path


def parse_target(url: str, policy: EgressPolicy, hosts: frozenset[str] | None) -> Target:
    """Shape and host checks; whether the port and http are allowed depends on the
    resolved addresses (trusted networks only), checked by the caller."""
    scheme, host, port, path = _parts(url)
    if not host:
        raise Refused("host_not_allowed", "URL sem host")
    if policy.mode == "restricted" and (hosts is None or host not in hosts):
        raise Refused("host_not_allowed", f"host {host} fora da lista do provider")
    default = 443 if scheme == "https" else 80
    return Target(scheme, host, port if port is not None else default, path)


def redacted(url: str) -> str:
    """For logs and audit: no credentials, no query string (signed URLs leak there)."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return "<URL malformada>"
    query = "?…" if parts.query else ""
    return f"{parts.scheme}://{host}{port}{parts.path}{query}"


def said(response: http.client.HTTPResponse) -> str:
    """The first words of a refusal, for the person: no tags, no controls, no e-mail."""
    try:
        text = response.read(4_096).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""
    text = re.sub(r"(?s)<(style|script).*?</\1>|<[^>]*>", " ", text)
    text = " ".join(re.sub(r"\S+(@|%40)\S+", "(e-mail)", text).split())
    text = "".join(c for c in text if c.isprintable())[:160]
    return f" ({text})" if text else ""
