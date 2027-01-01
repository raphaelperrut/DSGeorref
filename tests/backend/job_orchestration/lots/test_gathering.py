"""EPIC-070 Lote 2 (ADR-092 D5): the files of the lots a person marked, one of each or all."""

import csv
import io
import json
import uuid
import zipfile

import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery, table
from dsgeorref.contexts.job_orchestration.adapters.lots.gathering_http import gathered_view
from dsgeorref.contexts.job_orchestration.application.lots.gathering import (
    LotGathering,
    by_photo,
)
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from test_same_photo import _choose, _review, same  # noqa: F401

GEOTIFFS, REPORTS = "georreferenciadas", "relatorios"


@pytest.fixture
def taken(same):  # noqa: F811
    desk = same.desk
    gathering = LotGathering(desk.uow, desk.access, desk.around.names, delivery, same.keeper,
                             table.table, 1.0)  # fmt: skip

    def ended(name, photos, **into):
        """With everything a lot leaves of each photo, so that each one is asked for."""
        lot = same.ended(name, photos, **into)
        where = desk.around.output / name / "entrega"
        (where / GEOTIFFS).mkdir()
        (where / "pontos").mkdir()
        for photo in photos:
            (where / f"{GEOTIFFS}/{photo}.tif").write_bytes(b"")  # the older name, of this test
            (where / f"{GEOTIFFS}/{photo}_georref_epsg_4674.tif").write_text(f"{name} {photo}")
            (where / f"{GEOTIFFS}/{photo}_georref_epsg_4674.validity.tif").write_text("m")
            (where / f"pontos/{photo}-operacional-v1.csv").write_text("p")
        (where / "LICENCAS.txt").write_text(name)
        return lot

    def gather(*lots, best=True, who=None):
        return gathering.gather(who or desk.raphael, [lot["id"] for lot in lots], best=best)

    return type("Taken", (), {"same": same, "desk": desk, "ended": ended, "gather": gather})


def _tiffs(found):
    return {f.target.split("/", 1)[1]: f.content.read_text() for f in found.files
            if f.target.endswith("_epsg_4674.tif")}  # fmt: skip


def _table(found):
    made = next(f.content for f in found.files if f.lot_id is None)
    rows = list(csv.DictReader(io.StringIO(made.decode("utf-8-sig")), delimiter=";"))
    return [(r["Lote"], r["Foto"], r["Situação"]) for r in rows]


def test_one_of_each_photograph_goes_the_best_of_the_marked_lots(taken):
    first = taken.ended("Lote 1", {"a": ("x", "accepted", 20.0), "b": ("y", "accepted", 40.0),
                                   "so": ("z", "accepted", 9.0)})  # fmt: skip
    second = taken.ended("Lote 2", {"a": ("x", "accepted", 40.0), "b": ("y", "accepted", 20.0)})
    third = taken.ended("Lote 3", {"a": ("x", "accepted", 5.0)})
    found = taken.gather(first, second)
    assert (found.photos, found.repeated) == (3, 2)
    suffix = "_georref_epsg_4674.tif"
    assert _tiffs(found) == {f"a{suffix}": "Lote 1 a", f"b{suffix}": "Lote 2 b",
                             f"so{suffix}": "Lote 1 so"}  # fmt: skip
    assert _table(found) == [("Lote 1", "a", "pronta"), ("Lote 1", "so", "pronta"),
                             ("Lote 2", "b", "pronta")]  # fmt: skip
    targets = [f.target for f in found.files]
    assert len(set(targets)) == len(targets)
    for wanted in ("relatorios/b_georref.provenance.json", "pontos/b-operacional-v1.csv",
                   f"{GEOTIFFS}/b_georref_epsg_4674.validity.tif", "fotos.csv",
                   "licencas/Campo Grande Lote 1.txt"):  # fmt: skip
        assert wanted in targets
    # the third is the best of all, and only counts when it is marked too
    assert _tiffs(taken.gather(first, second, third))[f"a{suffix}"] == "Lote 3 a"
    # what a person chose counts here too, if its lot is marked
    _choose(taken.same, second, "a")
    assert _tiffs(taken.gather(first, second, third))[f"a{suffix}"] == "Lote 2 a"
    assert _tiffs(taken.gather(first, third))[f"a{suffix}"] == "Lote 3 a"


def test_every_photo_goes_in_the_folder_of_its_lot(taken):
    first = taken.ended("Lote 1", {"a": ("x", "accepted", 20.0)})
    second = taken.ended("Lote 2", {"a": ("x", "accepted", 40.0)})
    found = taken.gather(second, first, second, best=False)  # marked twice is marked
    assert (found.photos, found.repeated) == (2, 1)
    targets = {f.target: f for f in found.files}
    name = "georreferenciadas/a_georref_epsg_4674.tif"
    for lot in ("Lote 1", "Lote 2"):
        assert targets[f"Campo Grande {lot}/{name}"].content.read_text() == f"{lot} a"
        assert f"Campo Grande {lot}/fotos.json" in targets
    told = gathered_view(found)
    assert {f["lotId"] for f in told["files"]} == {None, str(first["id"]), str(second["id"])}
    assert all(f["sizeBytes"] == targets[f["target"]].size for f in told["files"])
    items = [(f.target, f.content) for f in found.files]
    with zipfile.ZipFile(io.BytesIO(b"".join(delivery.zipped(items)))) as archive:
        assert archive.testzip() is None and len(archive.namelist()) == len(found.files)


def test_a_refused_one_stays_out_and_another_with_the_same_name_has_its_own_place(taken):
    desk = taken.desk
    desk.access.may[desk.raphael, desk.other] = {"lot:create", "lot:read"}
    first = taken.ended("Lote 1", {"a": ("x", "reviewable", 20.0), "b": ("y", "reviewable", 1.0)})
    second = taken.ended("Lote 2", {"a": ("outra", "accepted", 40.0)}, into=desk.other)
    _review(desk, first, "b", "refused")
    found = taken.gather(first, second)
    assert (found.photos, found.repeated) == (2, 0)
    assert _tiffs(found) == {
        "a_georref_epsg_4674.tif": "Lote 1 a",
        "Vale do Araguaia Lote 2/a_georref_epsg_4674.tif": "Lote 2 a",
    }


def test_a_photo_that_ended_nowhere_is_told_and_one_that_another_lot_solved_is_not(taken):
    first = taken.ended("Lote 1", {"a": ("x", "accepted", 20.0)})
    where = taken.desk.around.output / "Lote 1/entrega/fotos.json"
    document = json.loads(where.read_text())
    target = taken.ended("Lote 2", {"b": ("y", "accepted", 20.0)})
    report = taken.desk.around.output / "Lote 2/entrega/relatorios/b_georref.provenance.json"
    solved = json.loads(report.read_text())["inputs"][0]["sha256"]
    for name, sha in (("b", solved), ("c", "c" * 64)):
        original = {"file": f"{name}.TIF", "path": None, "sha256": sha}
        document["photos"].append({"name": name, "georeferenced": None, "original": original,
                                   "reason": {"code": "rejected", "text": ""}})  # fmt: skip
    where.write_text(json.dumps(document))
    assert _table(taken.gather(first, target)) == [
        ("Lote 1", "a", "pronta"), ("Lote 1", "c", "sem georreferência"), ("Lote 2", "b", "pronta")
    ]  # fmt: skip


def test_all_the_marked_lots_or_none(taken, tmp_path):
    desk = taken.desk
    first = taken.ended("Lote 1", {"a": ("x", "accepted", 20.0)})
    waiting = desk.create(name="Lote 2")
    for lots in ((first, waiting), (first, {"id": uuid.uuid4()})):
        with pytest.raises(LotError, match="lot_not_found"):
            taken.gather(*lots)
    desk.access.may[desk.raphael, desk.other] = {"lot:create", "lot:read"}
    other = taken.ended("Lote 3", {"a": ("x", "accepted", 20.0)}, into=desk.other)
    desk.access.may[desk.ana, desk.other] = {"lot:read"}
    with pytest.raises(Denied):
        taken.gather(first, other, who=desk.ana)
    (desk.around.output / "Lote 1").rename(tmp_path / "longe")
    with pytest.raises(LotError, match="lot_not_found"):
        taken.gather(first, other)


def test_the_files_of_a_photo_are_found_by_its_name():
    files = ["georreferenciadas/foto_1_georref_epsg_4674.tif", "pontos/foto-1-operacional-v1.csv",
             "pontos/foto-1-2-ajuste-v1.csv", "recusadas/foto_1_georref_epsg_4674.tif",
             "relatorios/foto_1_2_georref.matching.provenance.json", "LEIA-ME.txt",
             "georreferenciadas/MI_2336.pdf"]  # fmt: skip
    assert by_photo(files, ["foto_1", "foto_1_2"]) == {
        "foto_1": files[:2], "foto_1_2": [files[2], files[4]]}  # fmt: skip
