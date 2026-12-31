"""What finished lots delivered, kept in the database (EPIC-037, ADR-089)."""

import json
import shutil
import time

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery, output
from dsgeorref.contexts.job_orchestration.application.lots.keeping import LotKeeper
from dsgeorref.contexts.job_orchestration.application.lots.removal import Removal

RING = [[-49.1, -17.0], [-49.0, -17.0], [-49.0, -17.1], [-49.1, -17.0]]


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def _delivers(folder, georeferenced=("a", "b"), error=12.5):
    photos = [
        {"name": n, "reason": None if n in georeferenced else {"code": "rejected", "text": ""},
         "georeferenced": {"file": f"{n}.tif", "path": f"/x/{n}.tif"} if n in georeferenced
         else None, "original": {"file": f"{n}.TIF", "path": None}}
        for n in ("b", "a", "c")
    ]  # fmt: skip
    summary = {"georeferenced": len(georeferenced), "not_georeferenced": 3 - len(georeferenced)}
    _write(folder / "entrega/fotos.json",
           {"schema_version": "1.1.0", "photos": photos, "summary": summary})  # fmt: skip
    features = [{"properties": {"name": n, "verdict": "accepted", "p50_m": error}}
                for n in georeferenced]  # fmt: skip
    _write(folder / "entrega/fotos.geojson", {"features": features})
    outline = {"geometry": {"type": "MultiLineString", "coordinates": [RING]},
               "properties": {"sheets": [{"mi": "2336", "inom": "SE-22-X-D-I"}]}}  # fmt: skip
    _write(folder / "entrega/contorno.geojson", {"schema_version": "1.0.0", "features": [outline]})
    places = [{"name": n, "longitude": -49.0, "latitude": -17.0, "turn_deg": 0} for n in "ab"]
    _write(folder / "onde/posicoes.json",
           {"schema_version": "1.0.0", "photos": places, "without_position": ["c"]})  # fmt: skip


@pytest.fixture
def ended(desk):
    def make(name="Lote 1"):
        row = desk.create(name=name)
        folder = desk.around.output / row["id"].hex
        _delivers(folder)
        with desk.uow() as store:
            now = store.now()
            begun = {"state": "running", "started_at": now, "output_path": str(folder)}
            lot = store.update(store.get(row["id"], lock=True), begun)
            store.update(lot, {"state": "succeeded", "finished_at": store.now()})
            return store.get(row["id"]), folder

    return make


@pytest.fixture
def keeper(desk):
    return LotKeeper(desk.uow, delivery, output.photos)


def _count(desk):
    with psycopg.connect(desk.dsn) as c:
        return tuple(
            c.execute(f"SELECT count(*) FROM jobs.{t}").fetchone()[0]
            for t in ("lot_results", "lot_photos")
        )


def test_the_lots_that_already_ended_are_kept_and_outlive_their_folder(desk, keeper, ended):
    (lot, folder), (other, gone) = ended(), ended("Lote 2")
    shutil.rmtree(gone)  # before anybody kept it: nothing to say of it, and it stops nothing
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    keeper.every()
    keeper.every()
    assert _count(desk) == (1, 3)
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before
    there, live = keeper.of([lot])[lot["id"]], delivery.photos(str(folder))
    shown, left = output.photos(folder, lot["gsd_m"])
    assert there["found"] == delivery.summary(str(folder))
    shutil.rmtree(folder)
    found = keeper.of([lot, other])
    assert found[lot["id"]] == there | {"missing": True}
    assert found[other["id"]] == {"missing": True, "format": None, "found": None}
    assert keeper.photos(lot["id"]) == live
    assert [p["name"] for p in keeper.photos(lot["id"])] == ["b", "a", "c"]  # as the folder had it
    assert keeper.ground(lot["id"]) == (json.loads(json.dumps(shown)), left) and left == ["c"]
    assert not folder.exists()  # looking makes nothing again


def test_the_folder_is_what_counts_while_it_is_there(desk, keeper, ended):
    lot, folder = ended()
    assert keeper.of([lot])[lot["id"]]["found"]["georeferenced"] == 2
    with psycopg.connect(desk.dsn) as c:
        (first,) = c.execute("SELECT kept_at FROM jobs.lot_results").fetchone()
    keeper.of([lot])
    with psycopg.connect(desk.dsn) as c:  # the same folder is not written again
        assert c.execute("SELECT kept_at FROM jobs.lot_results").fetchone() == (first,)
    time.sleep(0.01)
    _delivers(folder, georeferenced=("a",), error=99.0)
    shutil.rmtree(folder / "onde")  # the files of the search were cleaned
    assert keeper.of([lot])[lot["id"]]["found"]["georeferenced"] == 1
    assert [p["state"] for p in keeper.photos(lot["id"])] == ["none", "ready", "none"]
    assert keeper.photos(lot["id"])[1]["error_m"] == 99.0
    shown, left = keeper.ground(lot["id"])  # where they are stays
    assert [p["name"] for p in shown] == ["a", "b"] and left == ["c"]


def test_what_does_not_open_never_takes_the_place_of_what_was_kept(desk, keeper, ended):
    lot, folder = ended()
    keeper.lot(lot["id"])
    path = folder / "entrega/fotos.json"
    document = json.loads(path.read_text())
    _write(path, document | {"schema_version": "9.0.0"})
    refused = {"missing": False, "format": "refused", "found": None}
    assert keeper.of([lot])[lot["id"]] == refused
    _write(path, document | {"schema_version": "1.99.0"})
    assert keeper.of([lot])[lot["id"]]["format"] == "newer"
    path.write_text("{")  # half written
    assert keeper.of([lot])[lot["id"]]["format"] == "refused"
    shutil.rmtree(folder)
    kept = keeper.of([lot])[lot["id"]]
    assert kept["format"] == "newer" and kept["found"]["georeferenced"] == 2


def test_a_folder_that_cannot_be_copied_does_not_hide_the_others(desk, keeper, ended):
    (lot, folder), (other, _) = ended(), ended("Lote 2")
    document = json.loads((folder / "entrega/fotos.json").read_text())
    _write(folder / "entrega/fotos.json", document | {"summary": {}})
    found = keeper.of([lot, other])
    assert found[lot["id"]] == {"missing": False, "format": None, "found": None}
    assert found[other["id"]]["found"]["georeferenced"] == 2


def test_a_deleted_lot_leaves_nothing_kept(desk, keeper, ended):
    lot, _ = ended()
    keeper.lot(lot["id"])
    assert _count(desk) == (1, 3)
    desk.access.may[(desk.raphael, desk.project)] = {"lot:delete"}
    removal = Removal(desk.uow, desk.access, lambda _p: 0, lambda _l, _p: True)
    assert removal.lot(desk.raphael, lot["id"], files=False)
    assert _count(desk) == (0, 0)
    keeper.of([lot])  # someone was still looking at it
    keeper.lot(lot["id"])
    assert _count(desk) == (0, 0)


def test_a_lot_is_kept_as_soon_as_it_ends(desk, keeper):
    desk.kept = []
    desk.create()
    runner = desk.runner()
    runner.ended = desk.kept.append
    assert desk.scripts.arrived.acquire(timeout=10)
    lot, _server, _email, run = desk.scripts.started[0]
    run.say(code=0)
    deadline = time.monotonic() + 10
    while not desk.kept and time.monotonic() < deadline:
        time.sleep(0.02)
    assert desk.kept == [lot["id"]]
