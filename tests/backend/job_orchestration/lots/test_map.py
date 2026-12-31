"""The photos of a lot on the map, and the copy of photos that are on another disk (EPIC-032)."""

import json
import os
import threading
import uuid
from math import cos, radians
from pathlib import Path

import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots import backdrop, output, photos
from dsgeorref.contexts.job_orchestration.application.lots.checking import same_disk
from dsgeorref.contexts.job_orchestration.application.lots.mapping import LotMaps
from dsgeorref.contexts.job_orchestration.application.lots.ports import Server
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from dsgeorref.contexts.job_orchestration.domain.lots.outline import (
    METRES_PER_DEGREE,
    around,
    located,
    turned,
)

PLACE = {"longitude": -49.0, "latitude": -17.3}


def _write(path: Path, document) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8-sig")  # as PowerShell writes it
    return path


def _searched(folder: Path):
    rows = [{"name": n, "width": 1000, "height": 500} for n in ("a", "b", "c")]
    _write(folder / output.MOSAIC, {"schema_version": "1.2.0", "photos": rows})
    found = [{"name": "a", **PLACE, "turn_deg": 90.0}, {"name": "b", **PLACE, "turn_deg": 0.0}]
    places = {"schema_version": "1.0.0", "photos": found, "without_position": ["c"]}
    _write(folder / output.POSITIONS, places)


def _render(folder: Path, name: str, box=(-49.01, -17.31, -48.99, -17.30)):
    west, south, east, north = box
    step = (east - west) / 10, (south - north) / 10
    delivery = {"geotransform": [west, step[0], 0, north, 0, step[1]], "width": 10, "height": 10}
    size = {"width": 1000, "height": 500}
    grid = {"schema_version": "1.0.0", "photo": size, "delivery": delivery}
    _write(folder / f"{name}{output.GRID}", grid)
    _write(folder / f"{name}{output.RENDER}", {})


def test_a_photo_turned_clockwise_has_its_top_to_the_east():
    top_left, top_right, _, _ = turned((-49.0, 0.0), (2000.0, 1000.0), 90.0)
    assert top_left[0] > -49.0 and top_left[0] == pytest.approx(top_right[0])
    assert (top_left[1] - top_right[1]) * METRES_PER_DEGREE == pytest.approx(2000, rel=1e-3)


def test_the_outline_of_a_georeferenced_photo_fills_the_box_of_its_file():
    for turn in (0.0, 30.0, -75.0, 180.0):
        real = turned((-49.0, -17.3), (5000.0, 2500.0), turn)
        box = around([real], 0.0)
        assert box is not None
        found = located(box, (1000, 500), turn)
        assert all(p == pytest.approx(q, abs=2e-5) for p, q in zip(found, real, strict=True))
    # a turn that does not agree with the box, or none: the box itself
    wide = (-49.1, -17.31, -48.9, -17.29)
    square = [[-49.1, -17.29], [-48.9, -17.29], [-48.9, -17.31], [-49.1, -17.31]]
    assert located(wide, (1000, 500), 90.0) == square == located(wide, (1000, 500), None)


def test_the_map_follows_the_files_of_the_scripts(tmp_path):
    assert output.photos(tmp_path, 2.0) == ([], []) and output.counts(tmp_path) == (None, None)
    _searched(tmp_path)
    shown, left = output.photos(tmp_path, 2.0)
    assert [(p["name"], p["state"]) for p in shown] == [("a", "probable"), ("b", "probable")]
    assert left == ["c"] and output.counts(tmp_path) == (2, None)
    xs = [x for x, _ in shown[1]["outline"]]
    side = (max(xs) - min(xs)) * METRES_PER_DEGREE * cos(radians(17.3))
    assert side == pytest.approx(2000, rel=1e-3)

    cascade = tmp_path / "cascata"
    _render(cascade / "rodada-0/entrega", "b")
    assert output.counts(tmp_path) == (2, 1)
    _render(cascade / "entrega/rodada-1-loftr", "c")  # the search had not placed it
    shown, left = output.photos(tmp_path, 2.0)
    assert [p["state"] for p in shown] == ["probable", "georeferenced", "georeferenced"]
    assert left == []
    # at the end only what is delivered counts; a file still being written is not there yet
    _render(cascade / "entrega/final", "b")
    (cascade / f"entrega/final/a{output.RENDER}").write_text("{}")
    (cascade / f"entrega/final/a{output.GRID}").write_text('{"photo"')
    shown, left = output.photos(tmp_path, 2.0)
    assert [p["state"] for p in shown] == ["probable", "georeferenced"] and left == ["c"]
    (tmp_path / output.POSITIONS).write_text("[1")
    assert [p["name"] for p in output.photos(tmp_path, 2.0)[0]] == ["b"]


class Drawer:
    """Draws when the test lets it, and keeps what it was asked."""

    def __init__(self, works=True):
        self.asked, self.works = [], works
        self.go, self.done = threading.Semaphore(0), threading.Semaphore(0)

    def __call__(self, command):
        self.asked.append(command)
        assert self.go.acquire(timeout=10)
        if self.works:
            out = Path(command[command.index("--out") + 1])
            k = command.index("--bounds")
            bounds = [float(v) for v in command[k + 1 : k + 5]]
            out.parent.mkdir(exist_ok=True)
            out.write_bytes(b"jpg")
            out.with_suffix(".json").write_text(
                json.dumps({"bounds": bounds, "extent": [1, 2, 3, 4]})
            )
        self.done.release()
        return self.works

    def finish(self):
        self.go.release()
        assert self.done.acquire(timeout=10)


def _settled(backdrops, *given):
    """What it says once the thread has written down how it went."""
    for _ in range(200):
        found = backdrops.look(*given)
        if not found["coming"]:
            return found
        threading.Event().wait(0.01)
    raise AssertionError("it never ended")


def test_the_background_is_drawn_once_and_the_cbers_takes_the_place_of_the_landsat(tmp_path):
    folder, mosaic = tmp_path / "lote", tmp_path / "brasil.tif"
    mosaic.write_bytes(b"x")
    outlines = [turned((-49.0, -17.3), (5000.0, 5000.0), 0.0)]
    draw = Drawer()
    backs = backdrop.Backdrops(draw)
    assert backs.look(folder, [], mosaic) == {"image": None, "coming": False}
    for _ in range(3):
        assert backs.look(folder, outlines, mosaic) == {"image": None, "coming": True}
    folder.mkdir()
    draw.finish()
    first = _settled(backs, folder, outlines, mosaic)
    assert first["image"]["source"] == "landsat" and len(draw.asked) == 1
    assert backdrop.picture(folder, "landsat").read_bytes() == b"jpg"
    assert backdrop.picture(folder, "cbers") is None and backdrop.picture(folder, "../x") is None

    scene = tmp_path / "cbers.tif"
    _write(folder / output.SCENES, {"references": [str(scene)]})
    assert backs.look(folder, outlines, mosaic)["coming"] is False  # the scene is not there yet
    scene.write_bytes(b"x")
    found = backs.look(folder, outlines, mosaic)
    assert found["coming"] and found["image"]["source"] == "landsat"
    draw.finish()
    assert _settled(backs, folder, outlines, mosaic)["image"]["source"] == "cbers"
    # the national mosaic fills what the scenes do not reach
    assert draw.asked[1].index(str(scene)) < draw.asked[1].index(str(mosaic))
    # a photo out of the image: another one is made, and the old one stays meanwhile
    farther = [*outlines, turned((-48.0, -17.3), (5000.0, 5000.0), 0.0)]
    found = backs.look(folder, farther, mosaic)
    assert found["coming"] and found["image"]["source"] == "cbers"
    draw.finish()


def test_an_image_that_cannot_be_made_is_not_tried_again_and_again(tmp_path):
    mosaic = tmp_path / "brasil.tif"
    mosaic.write_bytes(b"x")
    draw = Drawer(works=False)
    backs = backdrop.Backdrops(draw)
    outlines = [turned((-49.0, -17.3), (5000.0, 5000.0), 0.0)]
    assert backs.look(tmp_path, outlines, mosaic)["coming"]
    draw.finish()
    assert _settled(backs, tmp_path, outlines, mosaic) == {"image": None, "coming": False}
    assert len(draw.asked) == 1


def test_only_who_may_read_the_lot_sees_its_map(desk, tmp_path):
    lot = desk.create()
    server = Server({"mosaic": str(tmp_path / "nada.tif")}, tmp_path, True)
    maps = LotMaps(desk.uow, desk.access, lambda: server, output.photos, output.area,
                   backdrop.Backdrops(lambda _: False), backdrop.picture,
                   lambda _folder, _region: {"seen": 1},
                   lambda _lot: ([{"name": "k", "outline": []}], ["z"]))  # fmt: skip
    empty = {"photos": [], "without_place": [], "image": None, "coming": False, "area": None}
    assert maps.look(desk.raphael, lot["id"]) == empty  # it still waits for its turn
    with pytest.raises(LotError, match="lot_not_found"):
        maps.image(desk.raphael, lot["id"], "landsat")
    folder = tmp_path / "saida/lote"
    _searched(folder)
    with desk.uow() as store:
        store.update(store.get(lot["id"], lock=True), {"output_path": str(folder)})
    assert len(maps.look(desk.raphael, lot["id"])["photos"]) == 2
    folder.rename(folder.with_name("outro-disco"))
    assert maps.look(desk.raphael, lot["id"])["photos"] == []  # it has not ended
    with desk.uow() as store:
        begun = store.update(store.get(lot["id"], lock=True),
                             {"state": "running", "started_at": store.now()})  # fmt: skip
        store.update(begun, {"state": "succeeded", "finished_at": store.now()})
    kept = {"photos": [{"name": "k", "outline": []}], "without_place": ["z"]}
    assert maps.look(desk.raphael, lot["id"]) == empty | kept
    assert not folder.exists()  # and nothing is made where it was
    for look in (maps.look, lambda who, which: maps.image(who, which, "landsat")):
        with pytest.raises(Denied):
            look(desk.ana, lot["id"])
        with pytest.raises(LotError, match="lot_not_found"):
            look(desk.raphael, uuid.uuid4())


def test_photos_of_another_disk_are_copied_whole_and_only_the_copy_goes_away(tmp_path, monkeypatch):
    source, folder = tmp_path / "voo", tmp_path / "saida"
    source.mkdir()
    for name in ("a.tif", "b.TIFF", "leia.txt"):
        (source / name).write_bytes(name.encode() * 10)
    os.utime(source / "a.tif", (1_000_000_000, 1_000_000_000))
    assert photos.bring(source, folder, lambda: True) == source  # one disk: nothing is copied
    monkeypatch.setattr(photos, "same_disk", lambda *_: False)
    assert photos.bring(source, folder, lambda: False) is None
    assert not list((folder / photos.COPY).glob("*.tif"))  # half of a photo is never a photo
    copy = photos.bring(source, folder, lambda: True)
    assert copy == folder / photos.COPY
    assert sorted(p.name for p in copy.iterdir()) == ["a.tif", "b.TIFF"]
    assert (copy / "a.tif").read_bytes() == (source / "a.tif").read_bytes()
    before = (copy / "a.tif").stat().st_ino
    photos.bring(source, folder, lambda: True)
    assert (copy / "a.tif").stat().st_ino == before  # it goes on from where it was
    photos.drop(folder)
    photos.drop(folder)
    assert not copy.exists() and len(list(source.iterdir())) == 3 and folder.is_dir()
    assert not same_disk(Path("/proc"), tmp_path) and same_disk(source, folder)


def test_a_lot_is_cancelled_while_its_photos_are_copied_and_the_copy_goes_away(desk):
    desk.scripts.slow = True
    lot = desk.create()
    desk.runner()
    for _ in range(500):
        if desk.scripts.brought:
            break
        threading.Event().wait(0.01)
    desk.lots.cancel(desk.raphael, lot["id"], "k" * 32)
    for _ in range(500):
        if desk.scripts.dropped:
            break
        threading.Event().wait(0.01)
    assert desk.lots.get(desk.raphael, lot["id"])["state"] == "cancelled"
    assert desk.scripts.dropped == [lot["id"]] and desk.scripts.started == []


def test_the_area_of_the_images_is_the_one_the_scripts_ask_for(tmp_path):
    from dsgeorref_geo.contexts.geometric_quality.adapters.corpus.lot_references import _request

    assert output.area(tmp_path) is None
    _searched(tmp_path)
    found = json.loads((tmp_path / output.POSITIONS).read_text(encoding="utf-8-sig"))
    for k, photo in enumerate(found["photos"]):
        photo |= {"name": f"foto-{k}", "longitude": -49.0 - k / 10, "latitude": -17.3 - k}
    _write(tmp_path / output.POSITIONS, found)
    boxes = [p["area"]["bounds"] for p in _request(found, {"decade": 1960})["photos"]]
    west, south, east, north = zip(*boxes, strict=True)
    asked = [min(west), min(south), max(east), max(north)]
    assert output.area(tmp_path) == pytest.approx(asked, abs=1e-4)
