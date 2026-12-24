"""A large file in pieces, for the source gateway (EPIC-101, ADR-075 D14).

A CBERS-4A scene has 2.8 GB, and the INPE sends some 0.26 MB/s per connection: three hours.
In the first real lot every connection ended after about 70 minutes, and each new try started
from zero, so the scene never arrived. `fetch_in_pieces` asks for a piece at a time
(HTTP Range), over one or more connections, into one file in the quarantine folder, and writes
down each piece that arrived. A piece that fails is asked for again, `TRIES` times in all; when
one does not come, the others stay, and the next call goes on from there.

`Pace` says how large the pieces are and how many come at once. With six at once the INPE got
no faster: its STAC server shares some 0.5 MB/s among the connections of one address, and
starves some; its image catalogue answered at 19 MB/s for half a minute and then not at all.
So two at once in general, and for the catalogue one, in larger pieces (`GENTLE`).

Each piece goes through every check of `fetch` (addresses, redirects, content type, deadline).
The server must answer with exactly the bytes asked, of a file of the size the offer declares;
one that does not raises `NoPieces`, and the gateway fetches the file whole. The SHA-256 is of
the whole file, read back at the end.
"""

import hashlib
import json
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ...domain.sources import EgressPolicy
from .addresses import NoPieces, Refused, redacted
from .fetching import (
    FetchResult,
    Progress,
    Resolver,
    Run,
    download,
    stored,
    system_resolver,
)

PIECE = 32 * 1024 * 1024
LARGE = 8 * PIECE  # below it, the file comes whole
TRIES = 6
AGAIN = ("network_error", "timeout", "http_error")
PAUSE_S = 5.0  # before the second try of a piece; it doubles at each one


@dataclass(frozen=True)
class Pace:
    piece: int = PIECE
    at_once: int = 2


GENTLE = Pace(4 * PIECE, 1)


@dataclass
class _Pieces:
    """The file being put together, and the list of what is already in it."""

    part: Path
    size: int
    piece: int = PIECE
    got: dict[int, int] = field(default_factory=dict)  # bytes of each piece, arrived or coming
    done: set[int] = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def listed(self) -> Path:
        return self.part.with_name(self.part.name + ".json")

    def span(self, k: int) -> tuple[int, int, int]:
        return k * self.piece, min(self.size, (k + 1) * self.piece) - 1, self.size

    def length(self, k: int) -> int:
        first, last, _ = self.span(k)
        return last - first + 1

    def resume(self) -> list[int]:
        """The pieces still missing. A file or a list that does not fit starts over."""
        every = range((self.size + self.piece - 1) // self.piece)
        try:
            listed = json.loads(self.listed.read_text(encoding="utf-8"))
            fits = listed["piece"] == self.piece and self.part.stat().st_size == self.size
            self.done = set(every) & set(listed["done"]) if fits else set()
        except (OSError, ValueError, KeyError, TypeError):
            self.done = set()
        if not self.done:
            with self.part.open("wb") as sink:
                sink.truncate(self.size)
        self.got = {k: self.length(k) for k in self.done}
        return [k for k in every if k not in self.done]

    def arrived(self, k: int) -> None:
        with self.lock:
            self.done.add(k)
            text = json.dumps({"piece": self.piece, "done": sorted(self.done)})
            fresh = self.listed.with_name(self.listed.name + ".novo")
            fresh.write_text(text, encoding="utf-8")
            os.replace(fresh, self.listed)


@dataclass
class _Job:
    url: str
    run: Run  # what every piece shares: policy, hosts, deadline and audit
    pieces: _Pieces
    stop: threading.Event = field(default_factory=threading.Event)
    why: Refused | None = None  # the refusal that stopped the others

    def heard(self, k: int) -> Progress:
        def tell(size: int, _total: int | None) -> None:
            if self.stop.is_set():
                raise Refused("network_error", "interrompido")
            with self.pieces.lock:
                self.pieces.got[k] = size
                if self.run.progress is not None:
                    self.run.progress(sum(self.pieces.got.values()), self.pieces.size)

        return tell

    def give_up(self, refused: Refused) -> Refused:
        self.why = self.why or refused
        self.stop.set()
        return self.why

    def fetch(self, k: int) -> tuple[str, int, str]:
        """One piece, tried again when the connection fails; (final URL, redirects, type)."""
        progress = self.heard(k)
        for turn in range(1, TRIES + 1):
            if self.stop.is_set():
                raise Refused("network_error", "interrompido")
            shared = self.run
            run = Run(shared.policy, shared.hosts, shared.resolver, shared.deadline, shared.clock,
                      shared.audit, progress, self.pieces.span(k))  # fmt: skip
            try:
                final_url, redirects, media, _, _ = download(self.url, run, self.pieces.part)
            except Refused as refused:
                run.note("piece_failed", piece=k, code=refused.code, turn=turn)
                again = refused.code in AGAIN and not isinstance(refused, NoPieces)
                if turn == TRIES or not again:
                    raise self.give_up(refused) from refused
                self.stop.wait(min(PAUSE_S * 2 ** (turn - 1), max(0.0, run.remaining())))
            else:
                self.pieces.arrived(k)
                return final_url, redirects, media
        raise Refused("network_error", "o pedaço não chegou")


def _digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _all(job: _Job, missing: list[int], at_once: int) -> tuple[str, int, str]:
    """Every missing piece; the first refusal that is not just the others stopping."""
    pool = ThreadPoolExecutor(at_once)
    try:
        first = job.fetch(missing[0])  # alone: it tells whether the server serves pieces
        for answer in [pool.submit(job.fetch, k) for k in missing[1:]]:
            answer.result()
    except Refused as refused:
        raise job.why or refused from refused
    finally:
        job.stop.set()  # the pieces still coming end at their next chunk
        pool.shutdown(wait=True, cancel_futures=True)
    return first


def fetch_in_pieces(
    url: str,
    policy: EgressPolicy,
    hosts: frozenset[str] | None,
    quarantine: Path,
    size: int,
    *,
    resolver: Resolver = system_resolver,
    expected_sha256: str | None = None,
    clock: Callable[[], float] = time.monotonic,
    progress: Progress | None = None,
    pace: Pace | None = None,
) -> FetchResult:
    """As `fetching.fetch`, for a file of `size` bytes."""
    if policy.mode == "offline":
        raise Refused("offline_blocked", "a política de saída é offline")
    if size > policy.limits.max_bytes:
        raise Refused("too_large", "tamanho acima do limite da política")
    run = Run(policy, hosts, resolver, clock() + policy.limits.total_timeout_s, clock)
    run.progress = progress
    quarantine.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{url}|{size}".encode()).hexdigest()[:16]
    pace = pace or Pace()
    pieces = _Pieces(quarantine / f".pedacos-{key}", size, pace.piece)
    missing = pieces.resume()
    run.note("pieces", url=redacted(url), missing=len(missing), here=len(pieces.done))
    final_url, redirects, media = url, 0, "image/tiff"
    try:
        if missing:
            final_url, redirects, media = _all(_Job(url, run, pieces), missing, pace.at_once)
        sha = _digest(pieces.part)
        reused = (quarantine / sha).exists()
        path = stored(pieces.part, quarantine, sha, expected_sha256)
    except Refused as refused:
        if isinstance(refused, NoPieces) or refused.code == "checksum_mismatch":
            pieces.part.unlink(missing_ok=True)
            pieces.listed.unlink(missing_ok=True)
        run.note("refused", code=refused.code)
        refused.audit = run.audit
        raise
    pieces.listed.unlink(missing_ok=True)
    run.note("stored", sha256=sha, bytes=size)
    found = FetchResult(sha, size, path, media, redacted(final_url), redirects, run.audit)
    found.reused = reused
    return found
