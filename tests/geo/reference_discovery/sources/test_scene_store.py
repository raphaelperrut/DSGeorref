"""EPIC-061 Lote 1 (ADR-093, REQ-CAC-001): a scene one lot downloaded serves the next ones."""

import hashlib
import io
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from dsgeorref.contexts.operator_experience.adapters.cli import main as cli
from dsgeorref_geo.contexts.geometric_quality.adapters.corpus import lot_references as lr
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search import (
    adopting,
    command,
    downloading,
    storing,
)
from dsgeorref_geo.contexts.reference_discovery.domain import sources as src
from dsgeorref_geo.contexts.reference_discovery.domain.acquisition import check_ledger
from jsonschema import Draft202012Validator
from test_reference_search import ROOT, SEARCH, _fetch_factory

HERE = ROOT / "contracts/contexts/reference_discovery/geo/cenas-guardadas"
PROFILES = ROOT / "infra/discovery-profiles"
CATALOGUES = SEARCH / "catalogos-de-cenas.json"
BASE = "https://data.inpe.br/bdc/data/landsat-2/2020/LT05_X"
RED, GREEN = "LT05_X_SR_B3.TIF", "LT05_X_SR_B2.TIF"
SCENE = {"scene_id": "LT05_X", "source_id": "landsat-tm", "url": f"{BASE}/{RED}",
         "size_bytes": None}  # fmt: skip


def _valid(store: Path) -> None:
    for name, where in (("stored-scene", "registros/*.json"), ("stored-scene-use", "usos/*/*")):
        schema = json.loads((HERE / f"{name}.schema.json").read_text("utf-8"))
        found = list(store.glob(where))
        assert found
        for path in found:
            Draft202012Validator(schema).validate(json.loads(path.read_text("utf-8")))


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(storing.STORE_ENV, str(tmp_path / "cenas-guardadas"))
    monkeypatch.setenv(storing.LOT_ENV, "lote-1")
    monkeypatch.delenv("DSGEOREF_INPE_EMAIL", raising=False)
    return tmp_path / "cenas-guardadas"


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The gateway with its policy, and the network replaced by `content`."""
    state: dict[str, Any] = {"asked": [], "content": b"banda "}

    def download(self: Any, offer: src.Offer, pace: Any = None) -> Any:
        assert self.availability(offer).downloadable
        state["asked"].append(offer.url)
        body = (state["content"] + offer.url.encode()).ljust(offer.size_bytes or 0)
        self.quarantine.mkdir(parents=True, exist_ok=True)
        path = self.quarantine / f"{len(state['asked'])}"
        path.write_bytes(body)
        kind = self.providers[offer.provider_id].capabilities().classes[offer.class_id]
        rights = kind.rights.document() | {
            "license": kind.license_id, "redistribution": kind.redistribution}  # fmt: skip
        return downloading.Download(
            offer, hashlib.sha256(body).hexdigest(), len(body), path, [], rights
        )

    monkeypatch.setattr(downloading.SourceGateway, "download", download)
    return state


def _fetch(folder: Path, scene: dict[str, Any] = SCENE, policy: Path | None = None) -> Any:
    profile = json.loads((PROFILES / "busca-espacotemporal-0.5.0.json").read_text("utf-8"))
    policy = policy or SEARCH / "egress-policy.json"
    here = downloading.SceneDownloads(CATALOGUES, profile, policy, folder, {})
    here.fetch(scene, [RED, GREEN])
    return here


def test_the_second_lot_downloads_nothing_and_takes_no_space(
    tmp_path: Path, store: Path, server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _fetch(tmp_path / "lote1/cenas")
    assert len(server["asked"]) == 2 and first.reused == []
    monkeypatch.setenv(storing.LOT_ENV, "lote-2")
    second = _fetch(tmp_path / "lote2/cenas")
    assert len(server["asked"]) == 2 and second.done == []
    assert [r["file"] for r in second.reused] == [RED, GREEN]
    assert [r["sha256"] for r in second.reused] == [d["sha256"] for d in first.done]
    for name in (RED, GREEN):
        one, other = tmp_path / "lote1/cenas" / name, tmp_path / "lote2/cenas" / name
        assert one.samefile(other) and one.stat().st_nlink == 3
    _valid(store)
    uses = [json.loads(p.read_text("utf-8")) for p in store.glob("usos/*/*.json")]
    assert sorted(u["lot"] for u in uses) == ["lote-1", "lote-1", "lote-2", "lote-2"]
    shutil.rmtree(tmp_path / "lote1")  # a lot that is deleted leaves the scene to the others
    assert len(_fetch(tmp_path / "lote3/cenas").reused) == 2


def test_without_a_store_each_lot_downloads_its_own(
    tmp_path: Path, server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(storing.STORE_ENV, raising=False)
    for lot in ("lote1", "lote2"):
        assert _fetch(tmp_path / lot).reused == []
    assert len(server["asked"]) == 4


def test_a_damaged_scene_leaves_and_is_downloaded_again(
    tmp_path: Path, store: Path, server: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    _fetch(tmp_path / "lote1")
    (kept,) = store.glob(f"arquivos/*/{RED}")
    good = kept.read_bytes()
    kept.write_bytes(good[:-1] + b"?")
    here = _fetch(tmp_path / "lote2")
    assert [d["file"] for d in here.done] == [RED] and (
        tmp_path / "lote2" / RED
    ).read_bytes() == good
    assert "se estragou" in capsys.readouterr().err
    (again,) = store.glob(f"arquivos/*/{RED}")
    assert again.read_bytes() == good and again.samefile(tmp_path / "lote2" / RED)
    for record in store.glob("registros/*.json"):
        record.write_text("{", "utf-8")  # nor does a broken record stop a lot
    assert len(_fetch(tmp_path / "lote3").done) == 2


def test_only_what_the_policy_and_the_rights_accept(
    tmp_path: Path, store: Path, server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch(tmp_path / "lote1")
    other = SCENE | {"size_bytes": 3}  # the catalogue says another file is there now
    assert [d["file"] for d in _fetch(tmp_path / "lote2", other).done] == [RED]
    policy = json.loads((SEARCH / "egress-policy.json").read_text("utf-8"))
    offline = tmp_path / "offline.json"
    offline.write_text(json.dumps(policy | {"mode": "offline"}), "utf-8")
    with pytest.raises(AssertionError):  # it goes to the gateway, which refuses
        _fetch(tmp_path / "lote3", policy=offline)
    assert not (tmp_path / "lote3" / RED).exists()
    held = storing.SceneStore(tmp_path / "outra", None)
    about = {"url": f"{BASE}/{RED}", "file": RED}
    assert not held.keep(tmp_path / "lote1" / RED, about, {"cache": "forbidden"}, ("0" * 64, 1))
    assert not held.folder.exists()


def test_a_disk_without_other_names_gets_a_copy_and_the_lot_goes_on(
    tmp_path: Path, store: Path, server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch(tmp_path / "lote1")

    def refuse(*_: Any) -> None:
        raise OSError("sem suporte")

    monkeypatch.setattr(os, "link", refuse)
    here = _fetch(tmp_path / "lote2")
    assert len(here.reused) == 2 and (tmp_path / "lote2" / RED).stat().st_nlink == 1
    far = SCENE | {"scene_id": "LT05_Y", "url": f"{BASE}Y/{RED}"}
    server["content"] = b"outra "
    assert len(_fetch(tmp_path / "lote3", far).done) == 2  # downloaded, only not kept
    assert len(list(store.glob("registros/*.json"))) == 2
    assert not list(tmp_path.rglob("*.parte"))


def test_the_first_scenes_of_a_lot_come_from_the_store_and_the_ledger_says_so(
    tmp_path: Path, mirror: str, store: Path, server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "_fetch", _fetch_factory(mirror))
    positions = tmp_path / "posicoes.json"
    photo = {"name": "Foto A", "longitude": -47.8, "latitude": -13.5}
    positions.write_text(json.dumps({"photos": [photo]}), "utf-8")
    yes = src.Availability("available", "")  # the recorded pages are of this computer
    monkeypatch.setattr(downloading.SourceGateway, "availability", lambda *_: yes)
    states, chosen = [], []
    for lot in ("lote1", "lote2"):
        out = tmp_path / lot / "cbers"
        report, _code = lr.references_file(positions, {
            "decade": 1960, "profile": str(PROFILES / "referencia-cbers-0.2.0.json"),
            "catalogues": str(CATALOGUES), "out": str(out), "lot_id": lot, "months": [5, 9],
            "policy": str(SEARCH / "egress-policy-cenas-inteiras.json"), "tries": 1,
            "acquisition_policy": str(PROFILES / "aquisicao-automatica-0.1.0.json")})  # fmt: skip
        assert len(report["references"]) == 1, report
        ledger = json.loads((out / "aquisicao.json").read_text("utf-8"))
        check_ledger(ledger)
        states.append(ledger["entries"][-1]["state"])
        chosen.append([s["scene_id"] for s in report["scenes"]])
    assert states == ["downloaded", "provided"] and chosen[0] == chosen[1]
    assert len(server["asked"]) == 1


def _lot(root: Path, name: str, body: bytes, written: str | None = None) -> Path:
    """What a lot made before the store left on the disk."""
    lot = root / name
    place = lot / "cascata/rodada-1"
    (place / "busca").mkdir(parents=True)
    (place / "cenas").mkdir()
    (place / "busca/reference-search.json").write_text(json.dumps({"scenes": [SCENE]}), "utf-8")
    for file in (RED, GREEN):
        (place / "cenas" / file).write_bytes(body + file.encode())
    (lot / "pedido.json").write_text(json.dumps({"Lote": name}), "utf-8")
    ledger = lot / "alternativas/r-1"
    ledger.mkdir(parents=True)
    sha = written or hashlib.sha256(body + RED.encode()).hexdigest()
    entry = {"scene_id": "LT05_X", "state": "downloaded", "evidence": {"sha256": sha}}
    (ledger / "aquisicao.json").write_text(json.dumps({"entries": [entry]}), "utf-8")
    return place / "cenas"


def _adopt(store: Path, *folders: Path) -> tuple[int, dict[str, Any]]:
    out = io.StringIO()
    argv = ["ops", "scene-store-adopt", str(store), "--lots", *map(str, folders)]
    code = cli.main([*argv, "--catalogues", str(CATALOGUES)], env={}, out=out)
    return code, json.loads(out.getvalue())


def test_the_scenes_of_the_lots_already_done_are_kept_once(
    tmp_path: Path, store: Path, server: Any
) -> None:
    one = _lot(tmp_path / "saida/projeto", "lote-a", b"igual ")
    other = _lot(tmp_path / "saida/projeto", "lote-b", b"igual ")
    size = (one / RED).stat().st_size + (one / GREEN).stat().st_size
    code, report = _adopt(store, tmp_path / "saida")
    assert code == adopting.OK and report["ok"], report
    assert [Path(r["lot"]).name for r in report["lots"]] == ["lote-a", "lote-b"]
    assert report["stored_bytes"] == size == report["freed_bytes"]
    assert (one / RED).samefile(other / RED)
    _valid(store)
    code, again = _adopt(store, tmp_path / "saida")
    assert code == adopting.OK and again["freed_bytes"] == 0 and again["stored_bytes"] == size
    assert len(_fetch(tmp_path / "novo").reused) == 2 and server["asked"] == []


def test_a_file_that_is_not_what_the_lot_wrote_is_not_kept(tmp_path: Path, store: Path) -> None:
    cenas = _lot(tmp_path / "saida", "lote-a", b"x", written="0" * 64)
    (cenas / "minha-imagem.tif").write_bytes(b"de uma pessoa")
    code, report = _adopt(store, tmp_path / "saida")
    assert code == adopting.SOME and len(report["problems"]) == 1
    assert "registrou ao baixar" in report["problems"][0]
    assert [p.name for p in store.glob("arquivos/*/*")] == [GREEN]
    assert _adopt(store, tmp_path / "nenhuma")[0] == adopting.UNUSABLE
