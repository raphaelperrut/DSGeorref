"""EPIC-058 Lote 4 (Owner's decision): a download shows its progress, speed and time left,
and a server that stops sending is a timeout long before the total deadline."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from dsgeorref_geo.contexts.reference_discovery.adapters.sources import fetching
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.addresses import Refused
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.progress import Progress
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
CONTRACT = ROOT / "contracts/contexts/reference_discovery/geo/gateway-de-fontes"
BODY = 256 * 400  # bytes the mirror serves (conftest.py)


def policy(total_timeout_s: float) -> src.EgressPolicy:
    document = json.loads((CONTRACT / "examples/egress-policy.example.json").read_text("utf-8"))
    document |= {"mode": "connected", "trusted_networks": ["127.0.0.0/8"]}
    document["limits"] = {**document["limits"], "total_timeout_s": total_timeout_s}
    return src.parse_policy(document)


def local(host: str, port: int) -> list[str]:
    return ["127.0.0.1"]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_progress_line_tells_size_share_speed_and_time_left() -> None:
    clock, stream = Clock(), io.StringIO()
    shown = Progress("BAND0", stream, every_s=10, clock=clock)
    clock.now = 100.0
    assert shown.line(340_000_000, 2_355_291_881) == (
        "BAND0: 340,0 MB de 2,36 GB (14%) · 3,4 MB/s · faltam ~10 min"
    )
    shown(340_000_000, 2_355_291_881)
    clock.now = 105.0
    shown(400_000_000, 2_355_291_881)  # less than 10 s later: nothing written
    clock.now = 106.0
    shown(2_355_291_881, 2_355_291_881)  # the end is always written
    lines = stream.getvalue().splitlines()
    assert len(lines) == 2 and lines[1].startswith("BAND0: 2,36 GB de 2,36 GB (100%)")
    assert "faltam" not in lines[1]
    unknown = Progress("x", stream, clock=clock)
    clock.now += 1.0
    assert unknown.line(5_000_000, None) == "x: 5,0 MB · 5,0 MB/s"


def test_fetch_reports_progress_and_a_stalled_server_times_out(
    mirror: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[int, Any]] = []
    fetched = fetching.fetch(
        f"{mirror}/ok.tif",
        policy(30),
        None,
        tmp_path,
        resolver=local,
        progress=lambda done, total: seen.append((done, total)),
    )
    assert fetched.size == BODY and seen[-1] == (BODY, BODY)
    assert [done for done, _ in seen] == sorted(done for done, _ in seen)
    monkeypatch.setattr(fetching, "IDLE_S", 0.5)  # the mirror stays silent for 1.5 s
    with pytest.raises(Refused) as stalled:
        fetching.fetch(f"{mirror}/pausa", policy(30), None, tmp_path / "q", resolver=local)
    assert stalled.value.code == "timeout"
    assert not any((tmp_path / "q").iterdir())
