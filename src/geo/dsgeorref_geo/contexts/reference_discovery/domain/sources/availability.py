"""Availability of an offer: may the gateway download it? (EPIC-027 Lote 1, REQ-SRC-002).

`decide(offer, provider, policy, today)` answers with one state and the reason, checking in this
order and stopping at the first that fails (fail closed: only `available` downloads):

| State | When |
|---|---|
| `offline_blocked` | the policy is offline |
| `provider_not_allowed` | the policy does not allow this provider (or the offer is another's) |
| `unavailable` | the provider has no download capability |
| `unclassified_blocked` | the offer's asset class is not declared by the provider |
| `paid_blocked` | the class costs money |
| `unknown_cost_blocked` | the class's cost is unknown |
| `requires_authorization` | the class needs an account or an agreement (no credentials, D4) |
| `unlicensed_blocked` | the class has no known licence |
| `rights_unrecorded_blocked` | the class has no rights record (a 1.0.0 document; EPIC-058) |
| `license_expired_blocked` | the review of the terms in the rights record expired |
| `host_not_allowed` | URL not https, with credentials or a port, or (restricted) a host the |
| | provider does not declare for download; http and a port pass only when the policy |
| | lists trusted networks, and the fetcher then requires the name to resolve inside them |
| `content_type_blocked` | the offer's media type is not allowed by the policy |
| `too_large_blocked` | the offer's declared size exceeds the policy's byte limit |
| `available` | everything above holds |

A purchase can never be the answer: no state starts one and no capability exists for it.
Whether the host resolves to a public address is checked at fetch time (Lote 2).
"""

from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from .capabilities import ProviderCapabilities
from .policy import EgressPolicy

STATES = (
    "available",
    "offline_blocked",
    "provider_not_allowed",
    "unavailable",
    "unclassified_blocked",
    "paid_blocked",
    "unknown_cost_blocked",
    "requires_authorization",
    "unlicensed_blocked",
    "rights_unrecorded_blocked",
    "license_expired_blocked",
    "host_not_allowed",
    "content_type_blocked",
    "too_large_blocked",
)


@dataclass(frozen=True)
class Offer:
    """One downloadable asset a provider offers."""

    provider_id: str
    class_id: str
    asset_id: str
    url: str
    media_type: str
    size_bytes: int | None = None
    sha256: str | None = None  # checked after download when the provider declares it
    crs: str | None = (
        None  # the CRS the provider declares (EPIC-058 Lote 3), checked after download
    )


@dataclass(frozen=True)
class Availability:
    state: str
    reason: str

    @property
    def downloadable(self) -> bool:
        return self.state == "available"


def _host_problem(url: str, allowed: frozenset[str], policy: EgressPolicy) -> str | None:
    """http and an explicit port are only for a trusted network (a local mirror): with
    trusted networks in the policy they pass here, and the fetcher accepts them only if
    the name resolves inside those networks."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "URL malformada"
    mirror = bool(policy.trusted_networks)
    if parts.scheme != "https" and not (mirror and parts.scheme == "http"):
        return "só https"
    if parts.username or parts.password:
        return "credenciais na URL"
    if port is not None and not mirror:
        return "porta explícita não é permitida"
    host = (parts.hostname or "").lower()
    if not host:
        return "URL sem host"
    if policy.mode == "restricted" and host not in allowed:
        return f"host {host} não é declarado pelo provider para download"
    return None


def _rights_problem(
    provider: ProviderCapabilities, class_id: str, today: str
) -> Availability | None:
    rights = provider.classes[class_id].rights
    if rights is None:
        return Availability(
            "rights_unrecorded_blocked", f"classe {class_id} sem registro de direitos"
        )
    if rights.valid_until < today:
        return Availability(
            "license_expired_blocked",
            f"revisão dos termos da classe {class_id} venceu em {rights.valid_until}",
        )
    return None


def _class_problem(
    provider: ProviderCapabilities, class_id: str, today: str
) -> Availability | None:
    asset_class = provider.classes.get(class_id)
    if asset_class is None:
        return Availability(
            "unclassified_blocked", f"classe {class_id} não declarada pelo provider"
        )
    if asset_class.cost == "paid":
        return Availability("paid_blocked", f"classe {class_id} é paga: o sistema nunca compra")
    if asset_class.cost != "free":
        return Availability("unknown_cost_blocked", f"custo da classe {class_id} é desconhecido")
    if asset_class.authorization != "none":
        return Availability(
            "requires_authorization", f"classe {class_id} exige {asset_class.authorization}"
        )
    if asset_class.license_id is None:
        return Availability("unlicensed_blocked", f"classe {class_id} sem licença conhecida")
    return _rights_problem(provider, class_id, today)


def held(provider: ProviderCapabilities, class_id: str, today: date | None = None) -> Availability:
    """May a copy already held (a local mirror, EPIC-058 Lote 2) be used? Cost and
    authorization were settled when it was acquired; a known licence and a rights record
    still in force are required, as for any acquisition."""
    asset_class = provider.classes.get(class_id)
    if asset_class is None:
        return Availability("unclassified_blocked", f"classe {class_id} não declarada")
    if asset_class.license_id is None:
        return Availability("unlicensed_blocked", f"classe {class_id} sem licença conhecida")
    day = (today or date.today()).isoformat()
    if blocked := _rights_problem(provider, class_id, day):
        return blocked
    return Availability("available", "licenciado, com direitos vigentes")


def decide(
    offer: Offer, provider: ProviderCapabilities, policy: EgressPolicy, today: date | None = None
) -> Availability:
    """`today` defaults to the current date; tests pass it to stay deterministic."""
    if policy.mode == "offline":
        return Availability("offline_blocked", "a política de saída é offline")
    if (
        offer.provider_id != provider.provider_id
        or provider.provider_id not in policy.allowed_providers
    ):
        return Availability("provider_not_allowed", f"provider {offer.provider_id} não permitido")
    download = provider.hosts.get("download")
    if download is None:
        return Availability("unavailable", "o provider não oferece download")
    day = (today or date.today()).isoformat()
    if blocked := _class_problem(provider, offer.class_id, day):
        return blocked
    if problem := _host_problem(offer.url, download, policy):
        return Availability("host_not_allowed", problem)
    if offer.media_type not in policy.content_types:
        return Availability("content_type_blocked", f"tipo {offer.media_type} não permitido")
    if offer.size_bytes is not None and offer.size_bytes > policy.limits.max_bytes:
        return Availability("too_large_blocked", "maior que o limite de bytes da política")
    return Availability(
        "available", "gratuito, sem autorização, licenciado, com direitos vigentes e na política"
    )
