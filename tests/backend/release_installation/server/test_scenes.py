"""EPIC-061 Lote 2 (ADR-093 D4, D5): the scenes kept, as the administrator sees and deletes them."""

import shutil
import uuid
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from dsgeorref.contexts.release_installation.adapters.server import scenes_http
from dsgeorref_geo.contexts.reference_discovery.adapters.scene_search.storing import SceneStore
from dsgeorref_geo.contexts.reference_discovery.adapters.sources.indexing import file_sha256

RIGHTS = {"license": "livre", "redistribution": "allowed", "attribution": "INPE",
          "commercial_use": "allowed", "share_alike": False, "cache": "allowed",
          "transformation": "allowed", "valid_until": "2999-01-01"}  # fmt: skip
TM = "LT05_L2SP_221072_19890406_20200916_02_T1"


@pytest.fixture
def around(tmp_path):
    """A lot of the system with two scenes, and what the desk asks of the server."""
    project, lot = uuid.uuid4(), uuid.uuid4()
    folder = tmp_path / "projeto/Lote_1"
    row = {"id": lot, "project_id": project, "name": "Lote 1", "state": "succeeded",
           "output_path": str(folder)}  # fmt: skip
    for scene, source, band in ((TM, "landsat-tm", "B3"), (TM, "landsat-tm", "B2"),
                                ("SEM_DATA", "outra-fonte", "B0")):  # fmt: skip
        path = folder / f"cascata/rodada-1/cenas/{scene}_{band}.tif"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"{scene}{band}".encode())
        about = {"url": f"https://data.inpe.br/{path.name}", "file": path.name, "scene_id": scene,
                 "source_id": source, "provider_id": "x", "class_id": "x"}  # fmt: skip
        kept = SceneStore(tmp_path / "cenas-guardadas", f"lote-{lot.hex[-12:]}")
        assert kept.keep(path, about, RIGHTS, file_sha256(path))
    rows, said, entered = [row], [], []
    access = SimpleNamespace(uow=lambda: nullcontext("store"))
    tx = SimpleNamespace(access=access, observe=lambda *told: said.append(told[2]))
    desk = SimpleNamespace(
        tx=tx, config=SimpleNamespace(paths={"output": str(tmp_path)}),
        enter=lambda _store, _caller, action: entered.append(action) or uuid.uuid4(),
    )  # fmt: skip
    store = SimpleNamespace(existing=lambda: rows)
    scenes = scenes_http.SceneDesk(desk, lambda: nullcontext(store), lambda ids: (
        {project: "Campo Grande"} if project in ids else {}))  # fmt: skip
    return SimpleNamespace(scenes=scenes, rows=rows, row=row, lot=lot, folder=folder, path=path,
                           said=said, entered=entered)  # fmt: skip


def test_each_scene_says_what_it_takes_and_who_uses_it(around):
    found = around.scenes.view(None)
    first, second = found["scenes"]
    assert found["sizeBytes"] == first["sizeBytes"] + second["sizeBytes"]
    assert (first["sceneId"], first["acquiredOn"]) == (TM, "1989-04-06")
    assert first["sizeBytes"] == 2 * len(f"{TM}B3")  # its bands together
    assert second["acquiredOn"] is None and second["attribution"] == "INPE"
    using = [{"lotId": str(around.lot), "name": "Lote 1", "projectName": "Campo Grande"}]
    assert first["lots"] == using == second["lots"] and around.entered == ["server:read"]
    around.rows.clear()  # the lot was deleted, and its files stayed
    told = around.scenes.view(None)["scenes"][0]["lots"]
    assert told == [{"lotId": None, "name": str(around.folder), "projectName": None}]


@pytest.mark.parametrize("state", ["running", "queued"])
def test_a_lot_in_progress_keeps_its_scenes(around, state):
    around.row["state"] = state
    with pytest.raises(LotError, match="lots_in_progress"):
        around.scenes.delete(None, "SEM_DATA")
    assert around.path.exists() and around.said == []


def test_by_order_it_leaves_and_the_disk_gets_it_back(around):
    size = around.path.stat().st_size
    assert around.scenes.delete(None, "SEM_DATA") == {"freedBytes": size, "filesLeft": False}
    assert not around.path.exists() and around.said == ["StoredSceneDeleted"]
    assert around.entered == ["server:update"]
    assert [s["sceneId"] for s in around.scenes.view(None)["scenes"]] == [TM]
    with pytest.raises(Denied, match="not_found"):
        around.scenes.delete(None, "SEM_DATA")


def test_only_what_nobody_uses_counts_as_room_for_a_new_lot(around, tmp_path):
    assert scenes_http.idle_bytes(str(tmp_path / "outra")) == 0
    assert scenes_http.idle_bytes(str(tmp_path)) == 0
    shutil.rmtree(around.folder)
    assert scenes_http.idle_bytes(str(tmp_path)) == 2 * len(f"{TM}B3") + len("SEM_DATAB0")


def test_the_date_of_a_scene_is_the_one_of_its_name():
    assert scenes_http.acquired("CBERS_4A_WPM_20200608_207_135_L4") == "2020-06-08"
    assert scenes_http.acquired("X_20201399_19840814") == "1984-08-14"
    assert scenes_http.acquired("SPOT1_013018") is None
