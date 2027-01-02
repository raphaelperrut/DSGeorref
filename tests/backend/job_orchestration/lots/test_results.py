"""What finished lots delivered, and their files (EPIC-034, ADR-085)."""

import asyncio
import io
import json
import os
import zipfile
from types import SimpleNamespace

import pytest
from dsgeorref.contexts.artifact_provenance.adapters import formats
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery, output, results_http
from dsgeorref.contexts.job_orchestration.application.lots.collection import LotCollection
from dsgeorref.contexts.job_orchestration.application.lots.keeping import LotKeeper
from dsgeorref.contexts.job_orchestration.application.lots.results import LotResults
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from fastapi import FastAPI

PHOTOS = {
    "schema_version": "1.1.0",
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
    "schema_version": "1.0.0",
    "features": [
        {
            "geometry": {"type": "MultiLineString", "coordinates": [RING]},
            "properties": {"sheets": [{"mi": "2336", "inom": "SE-22-X-D-I"}]},
        }
    ],
}


def _packed(folder, title):
    """What the package of a lot would have; `test_lot_reproduce.py` makes a real one."""
    kept = sorted(folder.glob("cascata/*.json"))
    told = {"photos": [{"name": p.stem} for p in kept], "left_out": [{"name": "b", "reason": "x"}]}
    return told, [("reproducao.json", title.encode()), *((p.name, p) for p in kept)] if kept else []


@pytest.fixture
def results(desk):
    return LotResults(
        desk.uow,
        desk.access,
        delivery,
        desk.around.names,
        lambda photo, out, _large: out if photo.is_file() else None,
        LotKeeper(desk.uow, delivery, output.photos),
        _packed,
        lambda _lot: {},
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
    found = results.photos(desk.raphael, lot)
    assert found["format"] == "readable"
    a, b, c = found["photos"]
    assert [p["state"] for p in (a, b, c)] == ["ready", "review", "none"]
    assert (a["error_m"], a["matcher"], a["file"]) == (12.5, "loftr", "georreferenciadas/a.tif")
    assert c["reason"] == "without_place" and c["file"] is None and c["error_m"] is None
    folder.rename(folder.with_name("outra"))
    kept = results.photos(desk.raphael, lot)  # the folder was moved
    assert (found["missing"], kept["missing"]) == (False, True)
    assert kept["photos"] == found["photos"]
    stopped, _ = _ended(desk, state="cancelled", name="Lote 2")
    assert results.photos(desk.raphael, stopped) is None
    with pytest.raises(Denied):
        results.photos(desk.ana, lot)


def test_the_heat_map_is_shown_alone_and_each_photo_says_its_deformation(desk, results):
    """EPIC-038 Lote 2 (ADR-094 D3, D5)."""
    lot, folder = _ended(desk)
    app = FastAPI()
    strict = {"X-Frame-Options": "DENY", "Content-Security-Policy": "default-src 'self'"}
    web = SimpleNamespace(headers=lambda: dict(strict))
    results_http._told(app, results, web)
    results_http._sent(app, results, web)
    ends = {r.path.rsplit("/", 1)[1]: r.endpoint for r in app.routes if "{lotId}" in r.path}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(results_http, "Caller", lambda *_: desk.raphael)
        told = json.loads(ends["result"](None, lot).body)["data"]  # a lot of before
        assert not told["heatMap"] and [p["deformation"] for p in told["photos"]] == [None] * 3
        assert ends["heat-map"](None, lot).status_code == 404
        (folder / "mapa-de-calor.html").write_text("<p>mapa</p>", encoding="utf-8")
        measured = json.loads(json.dumps(QUALITY))
        measured["features"][0]["properties"] |= {
            "stretch_pct": -6.4, "worst_m": None, "unmeasured_pct": 100.0, "warped": True,
        }  # fmt: skip
        (folder / "fotos.geojson").write_text(json.dumps(measured), encoding="utf-8")
        told = json.loads(ends["result"](None, lot).body)["data"]
        a, b, _c = told["photos"]
        assert told["heatMap"] and b["deformation"] is None
        assert a["deformation"] == {
            "overLimit": True, "stretchPercent": -6.4, "worstMeters": None,
            "unmeasuredPercent": 100.0,
        }  # fmt: skip
        sent = ends["heat-map"](None, lot)
        folder.rename(folder.with_name("outra"))  # the numbers stay; the map went with the folder
        told = json.loads(ends["result"](None, lot).body)["data"]
        assert told["folderMissing"] and not told["heatMap"]
        assert told["photos"][0]["deformation"]["overLimit"]
    assert sent.body == b"<p>mapa</p>" and sent.headers["content-type"].startswith("text/html")
    policy = sent.headers["content-security-policy"]
    assert "default-src 'none'" in policy and policy.endswith("sandbox allow-scripts")
    assert sent.headers["x-frame-options"] == "SAMEORIGIN"
    assert strict["X-Frame-Options"] == "DENY"  # only this page is shown inside another
    with pytest.raises(Denied):
        results.file(desk.ana, lot, "mapa-de-calor.html")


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


def _again(path, **changed):
    document = json.loads(path.read_text(encoding="utf-8")) | changed
    path.write_text(json.dumps(document), encoding="utf-8")


def test_a_lot_of_every_release_opens_and_one_of_another_version_says_so(desk, results):
    """EPIC-105 (ADR-088 D1 and D2): nothing disappears from the screens without a word."""
    desk.access.may[(desk.raphael, None)] = {"lot_history:read"}
    past = LotCollection(desk.uow, desk.access, desk.around.names, results.keeper)
    lot, folder = _ended(desk)
    output = folder.parent
    (folder / "relatorios").mkdir()
    where = {
        "lot-photos": folder / "fotos.json", "lot-package": folder / "pacote.json",
        "lot-outline": folder / "contorno.geojson", "lot-review": output / "revisao.json",
        "lot-location": output / "onde/posicoes.json",
        "relative-mosaic": output / "onde/mosaico/mosaico-relativo.json",
        "sgv-verdict": folder / "relatorios/a_georref.sgv-verdict.json",
        "output-grid": folder / "relatorios/a_georref.output-grid.json",
    }  # fmt: skip
    for path in where.values():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("{}", encoding="utf-8")

    def seen():
        (row,) = past.page(desk.raphael, None, None)["lots"]
        return results.photos(desk.raphael, lot)["format"], row["format"], row["found"] is None

    releases = formats.registry().releases
    assert "sprint-009-complete" in releases
    for wrote in releases.values():
        for name, path in where.items():
            _again(path, schema_version=wrote[name])
        assert seen() == ("readable", "readable", False)
        assert len(results.photos(desk.raphael, lot)["photos"]) == 3
    of_the_lot = ("lot-photos", "lot-package", "lot-outline", "lot-review")
    for name, path in where.items():
        major, listed = wrote[name].split(".")[0], name in of_the_lot
        _again(path, schema_version=f"{major}.99.0")
        assert seen() == ("newer", "newer" if listed else "readable", False), name
        assert len(results.photos(desk.raphael, lot)["photos"]) == 3
        for strange in (f"{int(major) + 1}.0.0", None):
            _again(path, schema_version=strange)
            assert seen() == ("refused", "refused" if listed else "readable", listed), name
            assert results.photos(desk.raphael, lot)["photos"] == []
        _again(path, schema_version=wrote[name])
    # what does not open can still be taken away
    _again(where["lot-photos"], schema_version="9.0.0")
    assert results.file(desk.raphael, lot, "georreferenciadas/a.tif").read_bytes() == b"a" * 3000


def test_the_package_to_do_the_photos_again_is_made_while_it_is_sent(desk, results):
    """EPIC-049 Lote 2 (ADR-090 D4)."""
    lot, folder = _ended(desk)
    app, asked = FastAPI(), []
    results_http._again(app, results, SimpleNamespace(headers=dict))
    told, package = (r.endpoint for r in app.routes if "/reproduction" in getattr(r, "path", ""))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(results_http, "Caller", lambda *_: asked.append(1) or desk.raphael)
        none = json.loads(told(None, lot).body)["data"]
        assert none == {"photos": 0, "leftOut": [{"name": "b", "reason": "x"}], "sizeBytes": 0}
        assert package(None, lot).status_code == 404
        (folder.parent / "cascata").mkdir()
        (folder.parent / "cascata/a.json").write_text("{}")
        found = json.loads(told(None, lot).body)["data"]
        assert (found["photos"], found["sizeBytes"]) == (1, len("Campo Grande Lote 1") + 2)
        sent = package(None, lot)

    async def whole():
        return b"".join([block async for block in sent.body_iterator])

    assert (
        "Campo%20Grande%20Lote%201%20-%20reprodu%C3%A7%C3%A3o.zip"
        in (sent.headers["content-disposition"])
    )
    with zipfile.ZipFile(io.BytesIO(asyncio.run(whole()))) as archive:
        assert archive.namelist() == ["reproducao.json", "a.json"] and archive.testzip() is None
    assert len(asked) == 4
    with pytest.raises(Denied):
        results.reproduction(desk.ana, lot)
    folder.rename(folder.with_name("outra"))
    with pytest.raises(LotError, match="lot_not_found"):
        results.reproduction(desk.raphael, lot)
