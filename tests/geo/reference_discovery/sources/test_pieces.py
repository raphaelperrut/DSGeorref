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

    monkeypatch.setattr(pieces, "Pace", lambda: pieces.GENTLE.__class__(10_000, 1))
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
