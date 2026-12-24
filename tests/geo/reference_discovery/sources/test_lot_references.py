"""EPIC-101 (ADR-075 D11): `ops lot-references`, the first scenes of a lot nobody gave scenes
for, searched on the recorded pages of the INPE and downloaded without anybody to ask."""

import json
from pathlib import Path
from typing import Any

import pytest
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import lot_references as lr
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search import command
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from test_reference_search import ROOT, SEARCH, _fetch_factory

PROFILES = ROOT / "infra/discovery-profiles"
UNDER = {"name": "Foto A", "longitude": -47.8, "latitude": -13.5}  # the scenes of the page
FAR = {"name": "Foto B", "longitude": -40.0, "latitude": -5.0}


class Server:
    """Downloads in place of the INPE: refuses each scene `failures` times, then gives it."""

    failures = 0
    asked: list[str]

    def __init__(self, catalogues: Path, profile: Any, policy: Path, folder: Path, options: Any):
        self.folder = folder
        src.parse_policy(json.loads(policy.read_text(encoding="utf-8")))

    def fetch(self, scene: Any, names: list[str]) -> None:
        Server.asked.append(scene["scene_id"])
        if Server.asked.count(scene["scene_id"]) <= Server.failures:
            raise OSError("conexão perdida")
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / names[0]).write_bytes(b"cena")


@pytest.fixture
def lot(tmp_path: Path, mirror: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(command, "_fetch", _fetch_factory(mirror))
    monkeypatch.setattr(lr, "SceneDownloads", Server)
    Server.failures, Server.asked = 0, []

    def run(photos: list[dict[str, Any]], **more: Any) -> tuple[dict[str, Any], int]:
        positions = tmp_path / "posicoes.json"
        positions.write_text(json.dumps({"photos": photos}), encoding="utf-8")
        options = {
            "decade": 1960,
            "profile": str(PROFILES / "referencia-cbers-0.1.0.json"),
            "catalogues": str(SEARCH / "catalogos-de-cenas.json"),
            "policy": str(SEARCH / "egress-policy-cenas-inteiras.json"),
            "acquisition_policy": str(PROFILES / "aquisicao-automatica-0.1.0.json"),
            "out": str(tmp_path / "cbers"),
            "lot_id": "lote-teste",
            "months": [5, 9],
        }
        return lr.references_file(positions, options | more)

    return run


def test_the_scenes_of_the_lot_are_chosen_and_downloaded(lot: Any, tmp_path: Path) -> None:
    Server.failures = 2
    report, code = lot([UNDER, FAR])
    assert code == 3 and report["photos_without_scene"] == ["foto-b"]  # it goes on without one
    (scene,) = report["references"]
    assert Path(scene).read_bytes() == b"cena" and Path(scene).name.endswith("_BAND0.tif")
    assert len(Server.asked) == 3  # two losses of connection, then the scene
    ledger = json.loads((tmp_path / "cbers/aquisicao.json").read_text(encoding="utf-8"))
    states = [e["state"] for e in ledger["entries"]]
    assert states == ["searched", "selected", "previewed", "downloaded"]
    # called again, nothing is searched or downloaded twice
    again, code = lot([UNDER, FAR])
    assert again["references"] == [scene] and len(Server.asked) == 3


def test_a_scene_that_never_comes_is_left_out(lot: Any) -> None:
    Server.failures = 9
    report, code = lot([UNDER])
    assert code == 3 and report["references"] == []
    assert "conexão perdida" in report["problems"][0]


def test_only_the_dry_season_and_only_what_the_policy_gets_by_itself(lot: Any) -> None:
    report, code = lot([UNDER], months=[10, 12])
    assert code == 3 and report["references"] == [] and Server.asked == []
    asks = str(PROFILES / "aquisicao-0.1.0.json")  # the policy that asks somebody
    report, code = lot([UNDER], acquisition_policy=asks)
    assert code == 3 and Server.asked == [] and "não baixa sozinha" in report["problems"][0]
    assert lot([])[1] == 1  # a lot without a single position


def test_only_a_scene_that_did_not_come_keeps_its_pieces(tmp_path: Path) -> None:
    for scene in ("veio", "outra", "faltou"):
        folder = tmp_path / "cenas" / scene / ".quarentena"
        folder.mkdir(parents=True)
        for name in (".parte-1", ".pedacos-a", ".pedacos-a.json"):
            (folder / name).write_bytes(b"x")
        (folder.parent / "cena.tif").write_bytes(b"x")
    lr._clean(tmp_path, {"faltou": "caiu"})
    left = {p.relative_to(tmp_path / "cenas").parts[0] for p in tmp_path.rglob(".p*")}
    assert left == {"faltou"} and len(list(tmp_path.rglob("cena.tif"))) == 3
