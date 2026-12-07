"""EPIC-027 Lote 2: safe fetching for the source gateway (REQ-SRC-001): allowlist,
timeout, limits and SSRF protection (private addresses, cloud metadata, DNS rebinding,
redirects, credentials in URLs)."""

import copy
import hashlib
import json
import socket
import ssl
from pathlib import Path
from typing import Any

import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.sources import fetching
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Refused, redacted
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
BASE = json.loads(
    (CONTRACT / "examples/egress-policy-restricted.example.json").read_text(encoding="utf-8")
)
BODY = bytes(range(256)) * 400  # 102 400 bytes, as the mirror serves (conftest.py)
PUBLIC = "93.184.215.14"


def policy(**changes: Any) -> src.EgressPolicy:
    document = copy.deepcopy(BASE)
    document["limits"].update(changes.pop("limits", {}))
    document.update(changes)
    return src.parse_policy(document)


CONNECTED = policy(mode="connected")
MIRROR = policy(
    mode="connected",
    trusted_networks=["127.0.0.0/8"],
    limits={"max_bytes": 200_000, "total_timeout_s": 3, "max_redirects": 2},
)


def resolver(*answers: str):
    calls: list[str] = []

    def resolve(host: str, port: int) -> list[str]:
        calls.append(host)
        return list(answers)

    resolve.calls = calls  # type: ignore[attr-defined]
    return resolve


@pytest.fixture
def no_sockets(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Records every connection attempt and refuses it: nothing leaves the test."""
    attempts: list[tuple[str, int]] = []

    def refuse(address: tuple[str, int], *args: Any, **kwargs: Any) -> socket.socket:
        attempts.append(address)
        raise ConnectionRefusedError("teste")

    monkeypatch.setattr(fetching.socket, "create_connection", refuse)
    return attempts


BLOCKED = [
    "10.0.0.5",
    "172.16.3.4",
    "192.168.0.10",
    "127.0.0.1",
    "169.254.169.254",
    "100.64.0.1",
    "0.0.0.0",
    "224.0.0.1",
    "255.255.255.255",
    "::1",
    "fc00::1",
    "fe80::1",
    "::ffff:10.0.0.1",
    "::ffff:169.254.169.254",
    "2002:a00:1::1",
    "64:ff9b::a9fe:a9fe",
]


@pytest.mark.parametrize("address", BLOCKED)
def test_ssrf_provider_gateway(
    tmp_path: Path, no_sockets: list[tuple[str, int]], address: str
) -> None:
    """REQ-SRC-001 canonical test: a name that resolves to any non-public address
    (private, loopback, link-local and cloud metadata, shared, multicast, and the IPv4
    hidden inside IPv6) is refused before any connection, in every mode."""
    with pytest.raises(Refused) as refused:
        fetching.fetch(
            "https://dados.exemplo.org/a.tif", CONNECTED, None, tmp_path, resolver=resolver(address)
        )
    assert refused.value.code == "address_blocked" and no_sockets == []
    assert list(tmp_path.iterdir()) == []


def test_one_private_answer_refuses_the_whole_name(tmp_path: Path, no_sockets) -> None:
    with pytest.raises(Refused, match="address_blocked"):
        fetching.fetch(
            "https://dados.exemplo.org/a.tif",
            CONNECTED,
            None,
            tmp_path,
            resolver=resolver(PUBLIC, "10.0.0.1"),
        )
    assert no_sockets == []


def test_offline_resolves_nothing(tmp_path: Path, no_sockets) -> None:
    resolve = resolver(PUBLIC)
    offline = src.parse_policy(
        json.loads((CONTRACT / "examples/egress-policy.example.json").read_text(encoding="utf-8"))
    )
    with pytest.raises(Refused, match="offline_blocked"):
        fetching.fetch("https://dados.exemplo.org/a.tif", offline, None, tmp_path, resolver=resolve)
    assert resolve.calls == [] and no_sockets == []


@pytest.mark.parametrize(
    ("url", "hosts"),
    [
        ("https://user:senha@dados.exemplo.org/a.tif", None),
        ("http://dados.exemplo.org/a.tif", None),  # plain http only inside trusted networks
        ("https://dados.exemplo.org:8443/a.tif", None),  # explicit port too
        ("ftp://dados.exemplo.org/a.tif", None),
        ("https://outro.exemplo.org/a.tif", frozenset({"dados.exemplo.org"})),  # restricted
    ],
)
def test_urls_outside_the_rules_are_refused(tmp_path: Path, no_sockets, url: str, hosts) -> None:
    mode = policy() if hosts else CONNECTED
    with pytest.raises(Refused, match="host_not_allowed"):
        fetching.fetch(url, mode, hosts, tmp_path, resolver=resolver(PUBLIC))
    assert no_sockets == []


def test_the_connection_goes_to_the_validated_address_only(tmp_path: Path, no_sockets) -> None:
    """DNS rebinding: the name is resolved once and the socket opens to that address."""
    resolve = resolver(PUBLIC)
    with pytest.raises(Refused, match="network_error"):
        fetching.fetch(
            "https://dados.exemplo.org/a.tif", CONNECTED, None, tmp_path, resolver=resolve
        )
    assert resolve.calls == ["dados.exemplo.org"] and no_sockets == [(PUBLIC, 443)]


def test_tls_checks_the_certificate_against_the_host_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    names: list[str | None] = []

    class Context:
        def wrap_socket(self, sock: Any, server_hostname: str | None = None) -> Any:
            names.append(server_hostname)
            raise ssl.SSLCertVerificationError("certificado de teste")

    monkeypatch.setattr(fetching.ssl, "create_default_context", Context)
    monkeypatch.setattr(fetching.socket, "create_connection", lambda *a, **k: object())
    with pytest.raises(Refused, match="network_error"):
        fetching.fetch(
            "https://dados.exemplo.org/a.tif", CONNECTED, None, tmp_path, resolver=resolver(PUBLIC)
        )
    assert names == ["dados.exemplo.org"]


def test_redacted_urls_hide_credentials_and_queries() -> None:
    assert redacted("https://u:p@h.org/a.tif?X-Amz-Signature=segredo") == "https://h.org/a.tif?…"


# --- a local mirror (trusted network 127.0.0.0/8) --------------------------------------


def test_a_trusted_mirror_downloads_into_quarantine(tmp_path: Path, mirror: str) -> None:
    result = fetching.fetch(
        f"{mirror}/ok.tif?token=segredo",
        MIRROR,
        None,
        tmp_path,
        expected_sha256=hashlib.sha256(BODY).hexdigest(),
    )
    assert result.sha256 == hashlib.sha256(BODY).hexdigest() and result.size == len(BODY)
    assert result.path == tmp_path / result.sha256 and result.path.read_bytes() == BODY
    assert [p.name for p in tmp_path.iterdir()] == [result.sha256]
    assert "segredo" not in json.dumps(result.audit) and result.final_url.endswith("/ok.tif?…")
    assert [e["event"] for e in result.audit] == ["connect", "response", "stored"]


def test_redirects_are_followed_and_checked_again(tmp_path: Path, mirror: str) -> None:
    result = fetching.fetch(f"{mirror}/redireciona", MIRROR, None, tmp_path)
    assert result.redirects == 1 and result.sha256 == hashlib.sha256(BODY).hexdigest()


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/pagina", "content_type_blocked"),
        ("/comprimido", "encoding_blocked"),
        ("/declara-grande", "too_large"),
        ("/grande", "too_large"),
        ("/laco", "too_many_redirects"),
        ("/metadados", "address_blocked"),
        ("/lento", "timeout"),
        ("/sem-location", "redirect_blocked"),
        ("/nao-existe", "http_error"),
        ("/dois-tamanhos", "http_error"),
    ],
)
def test_the_mirror_still_obeys_every_limit(
    tmp_path: Path, mirror: str, path: str, code: str
) -> None:
    limits = {"total_timeout_s": 1} if path == "/lento" else {}
    mode = policy(
        mode="connected",
        trusted_networks=["127.0.0.0/8"],
        limits={"max_bytes": 200_000, "max_redirects": 2, **({"total_timeout_s": 3} | limits)},
    )
    with pytest.raises(Refused) as refused:
        fetching.fetch(f"{mirror}{path}", mode, None, tmp_path)
    assert refused.value.code == code and refused.value.audit[-1] == {
        **refused.value.audit[-1],
        "event": "refused",
    }
    assert list(tmp_path.iterdir()) == []  # nothing left in quarantine


def test_a_wrong_checksum_leaves_nothing(tmp_path: Path, mirror: str) -> None:
    with pytest.raises(Refused, match="checksum_mismatch"):
        fetching.fetch(f"{mirror}/ok.tif", MIRROR, None, tmp_path, expected_sha256="0" * 64)
    assert list(tmp_path.iterdir()) == []


def test_restricted_mode_needs_the_provider_hosts(tmp_path: Path, mirror: str) -> None:
    restricted = policy(trusted_networks=["127.0.0.0/8"])
    with pytest.raises(Refused, match="host_not_allowed"):
        fetching.fetch(f"{mirror}/ok.tif", restricted, None, tmp_path)
    assert fetching.fetch(
        f"{mirror}/ok.tif", restricted, frozenset({"127.0.0.1"}), tmp_path
    ).size == len(BODY)


def test_https_never_falls_back_to_http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class Response:
        status = 302

        def getheader(self, name: str) -> str | None:
            return "http://dados.exemplo.org/a.tif" if name == "Location" else None

    class Connection:
        def close(self) -> None:
            pass

    target = fetching.Target("https", "dados.exemplo.org", 443, "/a.tif")
    monkeypatch.setattr(fetching, "_hop", lambda url, run: (target, Connection(), Response()))
    with pytest.raises(Refused, match="redirect_blocked"):
        fetching.fetch(
            "https://dados.exemplo.org/a.tif", CONNECTED, None, tmp_path, resolver=resolver(PUBLIC)
        )
