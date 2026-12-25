"""Fetching a URL safely for the source gateway (EPIC-027 Lote 2, REQ-SRC-001, ADR-047).

`fetch(url, policy, hosts, quarantine)`:
1. refuses everything when the policy is offline: no name is even resolved;
2. checks the URL (https; no credentials; in restricted mode, a host the provider
   declares) and resolves the name once; every address must be public, or the whole
   answer is refused, unless all of them are in the policy's trusted networks, the only
   place where plain http or an explicit port are accepted;
3. connects to the address it validated, never resolving again (DNS rebinding cannot
   swap it), with TLS still verifying the certificate against the host name;
4. sends a GET with no body and no credentials, and follows at most `max_redirects`
   redirects, each one checked again from step 2 (https never falls back to http);
5. accepts only a 200 with an allowed content type and no content encoding (no
   decompression bombs), within the byte limit (declared and actual) and the total
   deadline, streaming to a part file in the quarantine folder; a server that sends
   nothing for `IDLE_S` seconds is a `timeout` (EPIC-058 Lote 4), and a `progress`
   callback, when given, hears (bytes so far, bytes declared) after each chunk; a body
   shorter than declared is a connection that was cut, and is refused;
6. names the result by its SHA-256 (and checks it when the offer declares one).
Every step goes to the audit list, with URLs redacted (no credentials, no query
string). Any refusal raises `Refused` with a code and leaves nothing in quarantine.
Large files go through the same steps, a piece at a time (`pieces.py`).
"""

import hashlib
import http.client
import os
import socket
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from ...domain.sources import EgressPolicy
from .addresses import (
    Address,
    NoPieces,
    Refused,
    Target,
    check_addresses,
    parse_target,
    redacted,
    said,
    trusted,
)

Resolver = Callable[[str, int], list[str]]
REDIRECTS = (301, 302, 303, 307, 308)
CHUNK = 64 * 1024
IDLE_S = 120.0  # a read that waits longer than this for the next byte is a stalled server
Progress = Callable[[int, int | None], None]
USER_AGENT = "DSGeorref-source-gateway/1.0"


def system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


class PinnedHTTPConnection(http.client.HTTPConnection):
    """Talks to `address`, sends `Host: host`: the name is never resolved again."""

    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self.address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self.address, self.port), self.timeout)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Same pinning, and TLS verifies the certificate against the host name (SNI)."""

    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        self.tls = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self.tls)
        self.address = address

    def connect(self) -> None:
        raw = socket.create_connection((self.address, self.port), self.timeout)
        self.sock = self.tls.wrap_socket(raw, server_hostname=self.host)


@dataclass
class FetchResult:
    sha256: str
    size: int
    path: Path
    content_type: str
    final_url: str  # redacted
    redirects: int
    audit: list[dict[str, Any]] = field(default_factory=list)
    reused: bool = False  # the same content was already in quarantine (same SHA-256 name)


@dataclass
class Run:
    policy: EgressPolicy
    hosts: frozenset[str] | None
    resolver: Resolver
    deadline: float
    clock: Callable[[], float]
    audit: list[dict[str, Any]] = field(default_factory=list)
    progress: Progress | None = None
    span: tuple[int, int, int] | None = None  # first and last byte, and the size (pieces.py)

    def note(self, event: str, **data: Any) -> None:
        self.audit.append(
            {"at": datetime.now(UTC).isoformat(timespec="seconds"), "event": event, **data}
        )

    def remaining(self) -> float:
        left = self.deadline - self.clock()
        if left <= 0:
            raise Refused("timeout", "prazo total da política esgotado")
        return left


def _pinned(target: Target, run: Run) -> tuple[Address, bool]:
    addresses = check_addresses(run.resolver(target.host, target.port), run.policy)
    inside = all(trusted(a, run.policy) for a in addresses)
    default = 443 if target.scheme == "https" else 80
    if (target.scheme != "https" or target.port != default) and not inside:
        raise Refused("host_not_allowed", "http ou porta explícita só em rede confiável")
    return addresses[0], inside


def _open(
    target: Target, address: Address, run: Run
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    timeout = min(run.policy.limits.connect_timeout_s, run.remaining())
    kind = PinnedHTTPSConnection if target.scheme == "https" else PinnedHTTPConnection
    connection = kind(target.host, target.port, str(address), timeout)
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    if run.span is not None:
        headers["Range"] = f"bytes={run.span[0]}-{run.span[1]}"
    connection.request("GET", target.path, headers=headers)
    return connection, connection.getresponse()


def _content_problem(response: http.client.HTTPResponse, policy: EgressPolicy) -> Refused | None:
    media = (response.getheader("Content-Type") or "").split(";")[0].strip().lower()
    if media not in policy.content_types:
        return Refused("content_type_blocked", f"tipo {media or 'ausente'} não permitido")
    if (response.getheader("Content-Encoding") or "identity").strip().lower() != "identity":
        return Refused("encoding_blocked", "conteúdo comprimido não é aceito")
    declared = response.getheader("Content-Length")
    if declared is not None and not declared.strip().isdigit():
        return Refused("http_error", "Content-Length inválido ou repetido")
    if declared is not None and int(declared) > policy.limits.max_bytes:
        return Refused("too_large", "Content-Length acima do limite da política")
    return None


def _socket(
    connection: http.client.HTTPConnection, response: http.client.HTTPResponse
) -> socket.socket | None:
    """The socket the body comes from: the connection's, or, when the response will close
    the connection (HTTP/1.0, `Connection: close`), the one the response took over."""
    if connection.sock is not None:
        return connection.sock
    raw = getattr(response.fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    return sock if isinstance(sock, socket.socket) else None


def _receive(
    connection: http.client.HTTPConnection,
    response: http.client.HTTPResponse,
    run: Run,
    part: Path,
) -> tuple[str, int]:
    """Writes the body to `part`; in a run for a span, to its place in a file already there."""
    digest, size = hashlib.sha256(), 0
    declared = response.getheader("Content-Length")
    total = int(declared) if declared is not None and declared.strip().isdigit() else None
    with part.open("wb" if run.span is None else "r+b") as sink:
        sink.seek(run.span[0] if run.span is not None else 0)
        while True:
            if (sock := _socket(connection, response)) is not None:
                sock.settimeout(min(run.remaining(), IDLE_S))
            chunk = response.read(CHUNK)
            if not chunk:
                if total is not None and size != total:  # http.client says nothing of it
                    raise Refused("network_error", f"conexão cortada: {size} de {total} bytes")
                return digest.hexdigest(), size
            size += len(chunk)
            if size > run.policy.limits.max_bytes:
                raise Refused("too_large", "mais bytes que o limite da política")
            digest.update(chunk)
            sink.write(chunk)
            if run.span is not None:
                sink.flush()  # a piece is written down as soon as it is all here
            if run.progress is not None:
                run.progress(size, total)


def stored(part: Path, quarantine: Path, sha: str, expected: str | None) -> Path:
    if expected is not None and sha != expected:
        raise Refused("checksum_mismatch", "o SHA-256 baixado não é o declarado pela oferta")
    final = quarantine / sha
    os.replace(part, final)
    return final


def _hop(url: str, run: Run) -> tuple[Target, http.client.HTTPConnection, http.client.HTTPResponse]:
    target = parse_target(url, run.policy, run.hosts)
    address, inside = _pinned(target, run)
    run.note("connect", url=redacted(url), host=target.host, address=str(address), trusted=inside)
    connection, response = _open(target, address, run)
    run.note("response", url=redacted(url), status=response.status)
    return target, connection, response


def _status_problem(response: http.client.HTTPResponse, run: Run) -> Refused | None:
    """200, or, for a span, 206 with exactly the bytes asked of a file of the same size."""
    if run.span is None:
        return (
            None
            if response.status == 200
            else Refused("http_error", f"status {response.status}{said(response)}")
        )
    asked = "bytes {}-{}/{}".format(*run.span)
    if response.status == 206 and response.getheader("Content-Range") == asked:
        length = response.getheader("Content-Length")
        if length == str(run.span[1] - run.span[0] + 1):
            return None
    if response.status in (200, 206, 416):
        return NoPieces("http_error", "o servidor não entrega o arquivo em pedaços")
    return Refused("http_error", f"status {response.status}{said(response)}")


def _follow(
    url: str, run: Run
) -> tuple[str, int, http.client.HTTPConnection, http.client.HTTPResponse]:
    """The final 200 response, after at most `max_redirects` checked redirects."""
    for hop in range(run.policy.limits.max_redirects + 1):
        target, connection, response = _hop(url, run)
        if response.status not in REDIRECTS:
            if problem := _status_problem(response, run):
                connection.close()
                raise problem
            return url, hop, connection, response
        location = response.getheader("Location")
        connection.close()
        if not location:
            raise Refused("redirect_blocked", "redirect sem Location")
        following = urljoin(url, location)
        if target.scheme == "https" and following.lower().startswith("http:"):
            raise Refused("redirect_blocked", "redirect de https para http")
        run.note("redirect", url=redacted(url), to=redacted(following))
        url = following
    raise Refused("too_many_redirects", f"mais de {run.policy.limits.max_redirects} redirects")


def download(url: str, run: Run, part: Path) -> tuple[str, int, str, str, int]:
    """Network errors become refusals with a code; nothing else escapes."""
    try:
        final_url, redirects, connection, response = _follow(url, run)
        try:
            if problem := _content_problem(response, run.policy):
                raise problem
            content_type = (response.getheader("Content-Type") or "").split(";")[0].strip().lower()
            sha, size = _receive(connection, response, run, part)
        finally:
            connection.close()
    except TimeoutError as error:
        raise Refused("timeout", "a conexão excedeu o prazo") from error
    except Refused:
        raise
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise Refused("network_error", type(error).__name__) from error
    return final_url, redirects, content_type, sha, size


def fetch(
    url: str,
    policy: EgressPolicy,
    hosts: frozenset[str] | None,
    quarantine: Path,
    *,
    resolver: Resolver = system_resolver,
    expected_sha256: str | None = None,
    clock: Callable[[], float] = time.monotonic,
    progress: Progress | None = None,
) -> FetchResult:
    """`hosts`: the provider's hosts for this capability (required in restricted mode)."""
    if policy.mode == "offline":
        raise Refused("offline_blocked", "a política de saída é offline")
    run = Run(policy, hosts, resolver, clock() + policy.limits.total_timeout_s, clock)
    run.progress = progress
    quarantine.mkdir(parents=True, exist_ok=True)
    part = quarantine / f".parte-{os.getpid()}-{time.monotonic_ns()}"
    try:
        final_url, redirects, content_type, sha, size = download(url, run, part)
        reused = (quarantine / sha).exists()
        path = stored(part, quarantine, sha, expected_sha256)
    except Refused as refused:
        run.note("refused", code=refused.code)
        refused.audit = run.audit
        raise
    finally:
        part.unlink(missing_ok=True)
    run.note("stored", sha256=sha, bytes=size)
    found = FetchResult(sha, size, path, content_type, redacted(final_url), redirects, run.audit)
    found.reused = reused
    return found
