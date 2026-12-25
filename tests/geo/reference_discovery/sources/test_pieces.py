"""Large files in pieces (EPIC-101, ADR-075 D14): what arrived is never fetched again."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import BODY, Handler
from dsgeorref_geo.contexts.reference_discovery.adapters.sources import fetching, gateway, pieces
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src

SMALL = pieces.Pace(10_000, 6)
ONE = pieces.Pace(10_000, 1)
SHA = hashlib.sha256(BODY).hexdigest()
POLICY = src.parse_policy(
    json.loads(
        (Path(__file__).parents[4] / "infra/sources/busca-de-cenas/egress-policy.json").read_text(
            encoding="utf-8"
        )
    )
    | {"mode": "connected", "trusted_networks": ["127.0.0.0/8"]}
)


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Pieces of 10 000 bytes: eleven for the body. No pause between tries."""
    monkeypatch.setattr(pieces, "Pace", lambda: SMALL)
    monkeypatch.setattr(pieces, "PAUSE_S", 0.0)
    Handler.asked.clear()
    return POLICY


def test_the_file_is_put_together_from_its_pieces(tmp_path: Path, mirror: str, small: Any) -> None:
    heard: list[tuple[int, int | None]] = []
    got = pieces.fetch_in_pieces(f"{mirror}/pedacos.tif", small, None, tmp_path, len(BODY),
                                 progress=lambda n, t: heard.append((n, t)))  # fmt: skip
    assert got.sha256 == SHA and got.path.read_bytes() == BODY
    assert len(set(Handler.asked)) == 11 and heard[-1] == (len(BODY), len(BODY))
    assert [p.name for p in tmp_path.iterdir()] == [SHA]


def test_a_cut_connection_costs_one_piece(tmp_path: Path, mirror: str, small: Any) -> None:
    got = pieces.fetch_in_pieces(f"{mirror}/instavel.tif", small, None, tmp_path, len(BODY))
    assert got.path.read_bytes() == BODY
    assert sum(e["event"] == "piece_failed" for e in got.audit) == 10  # the last is short


def test_the_next_call_goes_on_from_there(
    tmp_path: Path, mirror: str, small: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole, calls = pieces.download, []

    def dies(url: str, run: Any, part: Path) -> Any:
        calls.append(run.span)
        if len(calls) > 4:
            raise fetching.Refused("network_error", "caiu")
        return whole(url, run, part)

    monkeypatch.setattr(pieces, "Pace", lambda: ONE)
    monkeypatch.setattr(pieces, "download", dies)
    url = f"{mirror}/pedacos.tif"
    with pytest.raises(fetching.Refused, match="caiu"):
        pieces.fetch_in_pieces(url, small, None, tmp_path, len(BODY))
    monkeypatch.setattr(pieces, "download", whole)
    Handler.asked.clear()
    got = pieces.fetch_in_pieces(url, small, None, tmp_path, len(BODY))
    assert got.path.read_bytes() == BODY and len(Handler.asked) == 7  # four were there


def test_a_server_without_pieces_or_another_size_is_told(
    tmp_path: Path, mirror: str, small: Any
) -> None:
    for name, size in (("ok.tif", len(BODY)), ("pedacos.tif", len(BODY) + 5)):
        with pytest.raises(fetching.NoPieces):
            pieces.fetch_in_pieces(f"{mirror}/{name}", small, None, tmp_path, size)
    assert list(tmp_path.iterdir()) == []


def test_a_body_shorter_than_declared_is_refused(tmp_path: Path, mirror: str, small: Any) -> None:
    with pytest.raises(fetching.Refused, match="conexão cortada"):
        fetching.fetch(f"{mirror}/cortado.tif", small, None, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("name", "ranges"), [("pedacos.tif", 11), ("ok.tif", 0)])
def test_the_gateway_takes_pieces_when_it_can(
    tmp_path: Path, mirror: str, small: Any, monkeypatch: pytest.MonkeyPatch, name: str, ranges: int
) -> None:
    monkeypatch.setattr(gateway, "LARGE", 50_000)
    monkeypatch.setattr(gateway.SourceGateway, "_check_crs", lambda *a: None)
    monkeypatch.setattr(
        gateway.SourceGateway, "availability", lambda *a: src.Availability("available", "")
    )
    offer = src.Offer("p", "c", "a", f"{mirror}/{name}", "image/tiff", len(BODY))

    class Provider:
        def capabilities(self) -> Any:
            rights = type("Class", (), {"rights": None, "license_id": "x", "redistribution": "y"})
            hosts = {"download": frozenset({"127.0.0.1"})}
            return type("C", (), {"provider_id": "p", "hosts": hosts, "classes": {"c": rights}})

    budget = src.Budget(1, small.limits.max_bytes)
    policy = replace(small, mode="restricted")
    got = gateway.SourceGateway(policy, [Provider()], tmp_path, budget).download(offer)
    assert got.sha256 == SHA and len(Handler.asked) == ranges


def test_one_request_for_all_that_is_missing(tmp_path: Path, mirror: str, small: Any) -> None:
    """As the image catalogue of the INPE wants it, going on from the pieces of the other
    address; a cut connection keeps the pieces that passed."""
    first, twin = f"{mirror}/pedacos.tif", f"{mirror}/instavel.tif"
    key = hashlib.sha256(f"{first}|{len(BODY)}".encode()).hexdigest()[:16]
    here = pieces._Pieces(tmp_path / f".pedacos-{key}", len(BODY), 2_000)
    here.resume()
    with here.part.open("r+b") as sink:
        sink.seek(20_000)
        sink.write(BODY[20_000:22_000])
    here.arrived(10)
    runs = replace(ONE, piece=2_000, single=True, same_as=first)
    heard: list[int] = []
    got = pieces.fetch_in_pieces(twin, small, None, tmp_path, len(BODY), pace=runs,
                                 progress=lambda n, t: heard.append(n))  # fmt: skip
    assert got.path.read_bytes() == BODY and heard[0] == 2_000 and heard[-1] == len(BODY)
    last = len(BODY) - 1  # each one cut after 5 000 bytes: two pieces of it had passed
    assert Handler.asked[:3] == [f"bytes={k}-{last}" for k in (0, 4_000, 8_000)]
    assert all(a.endswith(f"-{last}") for a in Handler.asked)


@pytest.mark.parametrize(("status", "asked"), [(403, 1), (429, pieces.TRIES)])
def test_a_403_is_not_asked_again(
    tmp_path: Path, small: Any, monkeypatch: pytest.MonkeyPatch, status: int, asked: int
) -> None:
    calls: list[int] = []

    def refuses(url: str, run: Any, part: Path) -> Any:
        calls.append(status)
        raise fetching.Refused("http_error", f"status {status}")

    monkeypatch.setattr(pieces, "download", refuses)
    with pytest.raises(fetching.Refused, match=str(status)):
        pieces.fetch_in_pieces("https://exemplo.org/x.tif", small, None, tmp_path, len(BODY))
    assert len(calls) == asked


def test_a_pace_with_a_time_stops_asking_and_keeps_what_came(
    tmp_path: Path, mirror: str, small: Any
) -> None:
    now = iter([0.0, 0.0, *[1.0] * 9])
    seen: list[float] = []

    def clock() -> float:
        seen.append(next(now, 700.0))
        return seen[-1]

    url = f"{mirror}/pedacos.tif"
    with pytest.raises(pieces.Paused):
        pieces.fetch_in_pieces(url, small, None, tmp_path, len(BODY), clock=clock,
                               pace=replace(ONE, for_s=600.0))  # fmt: skip
    came = len(Handler.asked)
    assert 0 < came < 11
    got = pieces.fetch_in_pieces(url, small, None, tmp_path, len(BODY))
    assert got.path.read_bytes() == BODY and len(Handler.asked) == 11  # none twice
