"""What finished lots delivered, their files and the history (EPIC-034, ADR-085)."""

import io
import json
import os
import zipfile

import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery
from dsgeorref.contexts.job_orchestration.application.lots.results import LotResults
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

PHOTOS = {
    "summary": {"photos": 3, "georeferenced": 2, "not_georeferenced": 1},
    "photos": [
        {"name": n, "georeferenced": {"file": f"georreferenciadas/{n}.tif", "path": f"/x/{n}.tif"},
         "original": {"file": f"f{k}.TIF", "path": f"/fotos/f{k}.TIF"}, "reason": None}
        for k, n in enumerate(("a", "b"))
    ] + [{"name": "c", "georeferenced": None, "original": {"file": "f9.TIF", "path": None},
          "reason": {"code": "without_place", "text": "x"}}],
}  # fmt: skip
QUALITY = {"features": [
    {"properties": {"name": "a", "verdict": "accepted", "p50_m": 12.5, "matcher": "loftr"}},
    {"properties": {"name": "b", "verdict": "reviewable", "p50_m": 40.0}},
]}  # fmt: skip
RING = [[-49.1, -17.0], [-49.0, -17.0], [-49.0, -17.1], [-49.1, -17.0]]
OUTLINE = {
    "features": [
        {
            "geometry": {"type": "MultiLineString", "coordinates": [RING]},
            "properties": {"sheets": [{"mi": "2336", "inom": "SE-22-X-D-I"}]},
        }
    ]
}


@pytest.fixture
def results(desk):
    return LotResults(
        desk.uow,
        desk.access,
        delivery,
        desk.around.names,
        lambda photo, out, _large: out if photo.is_file() else None,
    )


def _ended(desk, person=None, into=None, state="succeeded", outline=True, **changed):
    row = desk.create(person or desk.raphael, into or desk.project, **changed)
    output = desk.around.output / row["id"].hex
    folder = output / "entrega"
    (folder / "georreferenciadas").mkdir(parents=True)
    given = {"fotos.json": PHOTOS, "fotos.geojson": QUALITY} | (
        {"contorno.geojson": OUTLINE} if outline else {}
    )
    for name, document in given.items():
        (folder / name).write_text(json.dumps(document), encoding="utf-8")
    for name in ("a", "b"):
        (folder / f"georreferenciadas/{name}.tif").write_bytes(name.encode() * 3000)
    with desk.uow() as store:
        now = store.now()
        begun = {"state": "running", "started_at": now, "output_path": str(output)}
        lot = store.update(store.get(row["id"], lock=True), begun)
        store.update(lot, {"state": state, "finished_at": store.now()})
    return row["id"], folder


def test_every_photo_says_how_it_ended_how_good_it_is_and_why_not(desk, results):
    lot, folder = _ended(desk)
    a, b, c = results.photos(desk.raphael, lot)
    assert [p["state"] for p in (a, b, c)] == ["ready", "review", "none"]
    assert (a["error_m"], a["matcher"], a["file"]) == (12.5, "loftr", "georreferenciadas/a.tif")
    assert c["reason"] == "without_place" and c["file"] is None and c["error_m"] is None
    folder.rename(folder.with_name("outra"))
    assert results.photos(desk.raphael, lot) is None  # the folder was moved
    stopped, _ = _ended(desk, state="cancelled", name="Lote 2")
    assert results.photos(desk.raphael, stopped) is None
    with pytest.raises(Denied):
        results.photos(desk.ana, lot)


def test_only_a_georeferenced_photo_of_the_lot_has_a_picture(desk, results):
    lot, folder = _ended(desk)
    assert results.picture(desk.raphael, lot, "a") == folder.parent / "mapa/fotos/a.webp"
    (folder / "georreferenciadas/b.tif").unlink()
    for name in ("b", "c", "../../entrega/georreferenciadas/a", ""):
        with pytest.raises(LotError, match="lot_not_found"):
            results.picture(desk.raphael, lot, name)
    with pytest.raises(Denied):
        results.picture(desk.ana, lot, "a")


def test_only_what_is_in_the_lists_can_be_taken(desk, results, tmp_path):
    lot, folder = _ended(desk)
    (tmp_path / "segredo.txt").write_text("x")
    os.symlink(tmp_path / "segredo.txt", folder / "atalho.txt")
    found = results.files(desk.raphael, lot)
    assert found["path"] == str(folder)
    assert [n for n, _ in found["files"]] == [
        "contorno.geojson", "fotos.geojson", "fotos.json",
        "georreferenciadas/a.tif", "georreferenciadas/b.tif",
    ]  # fmt: skip
    # the photographs the lot is of and that are still there: neither the others nor f9
    assert [n for n, _ in found["originals"]["files"]] == ["originais/f0.TIF", "originais/f1.TIF"]
    assert results.file(desk.raphael, lot, "georreferenciadas/a.tif").read_bytes() == b"a" * 3000
    assert results.file(desk.raphael, lot, "originais/f1.TIF").name == "f1.TIF"
    outside = ("../pedido.json", str(tmp_path / "segredo.txt"), "atalho.txt", "originais/f2.TIF",
               "originais/../../segredo.txt", "georreferenciadas", "")  # fmt: skip
    for name in outside:
        with pytest.raises(LotError, match="lot_not_found"):
            results.file(desk.raphael, lot, name)
    for asked in (results.files, lambda who, which: results.file(who, which, "fotos.json"),
                  lambda who, which: results.every_file(who, which, originals=True)):  # fmt: skip
        with pytest.raises(Denied):
            asked(desk.ana, lot)


def test_the_whole_lot_goes_as_one_zip_that_is_not_written_on_the_server(desk, results):
    lot, folder = _ended(desk)
    before = sorted(folder.parent.rglob("*"))
    name, items = results.every_file(desk.raphael, lot, originals=False)
    assert name == "Campo Grande Lote 1"
    with zipfile.ZipFile(io.BytesIO(b"".join(delivery.zipped(items)))) as archive:
        assert archive.testzip() is None and len(archive.namelist()) == 5
        assert archive.read("georreferenciadas/b.tif") == b"b" * 3000
    _, items = results.every_file(desk.raphael, lot, originals=True)
    with zipfile.ZipFile(io.BytesIO(b"".join(delivery.zipped(items)))) as archive:
        assert archive.read("originais/f0.TIF") == b"x"
    assert sorted(folder.parent.rglob("*")) == before


def test_the_history_has_the_lots_of_each_person_and_the_administrator_sees_all(desk, results):
    lot, folder = _ended(desk)
    other, moved = _ended(desk, desk.ana, desk.other)
    _ended(desk, state="cancelled", name="Lote 2")
    old, _ = _ended(desk, outline=False, name="Lote 3")
    desk.access.may[(desk.raphael, None)] = {"lot_history:read"}
    desk.access.may[(desk.ana, None)] = {"lot_history:read", "lot_history:read_all"}
    third, first = results.history(desk.raphael)
    assert (first["lot"]["id"], third["lot"]["id"]) == (lot, old)
    assert first["path"] == str(folder) and first["project_name"] == "Campo Grande"
    assert first["found"] == {"georeferenced": 2, "others": 1, "outline": [RING],
                              "sheets": ["2336"], "inom": ["SE-22-X-D-I"]}  # fmt: skip
    assert third["found"]["outline"] == [] and third["found"]["georeferenced"] == 2
    moved.rename(moved.with_name("outra"))
    seen = {row["lot"]["id"]: row for row in results.history(desk.ana)}
    assert set(seen) == {lot, other, old}
    assert seen[other]["found"] is None and seen[other]["opens"] and not seen[lot]["opens"]
    with pytest.raises(Denied):  # seeing it in the history does not open it
        results.photos(desk.ana, lot)
