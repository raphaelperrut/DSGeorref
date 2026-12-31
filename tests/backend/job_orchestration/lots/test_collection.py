"""The history of the lots: search, pages, the list to take away and a moved folder (EPIC-037)."""

import csv
import hashlib
import io
import json
import shutil
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery, output, removing, table
from dsgeorref.contexts.job_orchestration.adapters.lots.collection_http import _geopackage, drawn
from dsgeorref.contexts.job_orchestration.application.lots.collection import LotCollection
from dsgeorref.contexts.job_orchestration.application.lots.keeping import LotKeeper
from dsgeorref.contexts.job_orchestration.application.lots.moving import LotMoves
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from dsgeorref.contexts.job_orchestration.domain.lots.searching import plain, search, sheet

RING = [[-49.1, -17.0], [-49.0, -17.0], [-49.0, -17.1], [-49.1, -17.0]]
SHEETS = {"2336": "SE-22-X-D-I", "2520": "SF-21-X-B-III"}


def _delivers(folder, lot, names, mi, date):
    """An output folder as the scripts leave it; the last photo has no GeoTIFF."""
    inside = folder / "entrega"
    (inside / "georreferenciadas").mkdir(parents=True)
    photos, features = [], []
    for k, name in enumerate(names):
        file = f"georreferenciadas/{name}.tif" if k < len(names) - 1 else None
        photos.append({
            "name": name, "georeferenced": file and {"file": file, "path": f"/x/{file}"},
            "original": {"file": f"{name}.TIF", "path": None},
            "reason": None if file else {"code": "without_place", "text": ""},
        })  # fmt: skip
        if file:
            (inside / file).write_bytes(name.encode() * 3000)
            features.append({"properties": {"name": name, "verdict": "reviewable", "p50_m": 12.5,
                                            "date": date}})  # fmt: skip
    summary = {"georeferenced": len(names) - 1, "not_georeferenced": 1}
    outline = {"geometry": {"type": "MultiLineString", "coordinates": [RING]},
               "properties": {"sheets": [{"mi": mi, "inom": SHEETS[mi]}]}}  # fmt: skip
    for name, document in {
        "fotos.json": {"schema_version": "1.1.0", "photos": photos, "summary": summary},
        "fotos.geojson": {"features": features},
        "contorno.geojson": {"schema_version": "1.0.0", "features": [outline]},
    }.items():
        (inside / name).write_text(json.dumps(document), encoding="utf-8")
    places = [{"name": n, "longitude": -49.0, "latitude": -17.0, "turn_deg": 0} for n in names[:-1]]
    (folder / "onde").mkdir()
    (folder / "onde/posicoes.json").write_text(
        json.dumps({"schema_version": "1.0.0", "photos": places, "without_position": names[-1:]})
    )
    files = [{"name": p.relative_to(inside).as_posix(), "bytes": p.stat().st_size,
              "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
             for p in sorted(inside.rglob("*")) if p.is_file()]  # fmt: skip
    code = f"lote-{lot.hex[-12:]}"
    (inside / "pacote.json").write_text(
        json.dumps({"schema_version": "1.1.0", "lot_id": f"{code}-1", "files": files})
    )
    (folder / "pedido.json").write_text(json.dumps({"Saida": str(folder), "Lote": code}))


@pytest.fixture
def ended(desk):
    def make(name, person=None, into=None, photos=("a", "b", "c"), mi="2336", when=None, date=None):
        row = desk.create(person or desk.raphael, into or desk.project, name=name)
        folder = desk.around.output / row["id"].hex
        _delivers(folder, row["id"], list(photos), mi, date)
        when = when or datetime.now(UTC)
        with desk.uow() as store:
            begun = {"state": "running", "started_at": when, "output_path": str(folder)}
            lot = store.update(store.get(row["id"], lock=True), begun)
            store.update(lot, {"state": "succeeded", "finished_at": when})
        return row["id"], folder

    return make


@pytest.fixture
def past(desk):
    desk.access.may[(desk.raphael, None)] = {"lot_history:read"}
    desk.access.may[(desk.ana, None)] = {"lot_history:read", "lot_history:read_all"}
    keeper = LotKeeper(desk.uow, delivery, output.photos)
    return LotCollection(desk.uow, desk.access, desk.around.names, keeper)


@pytest.fixture
def moves(desk, past):
    return LotMoves(desk.uow, desk.access, desk.around, delivery, past.keeper)


def _names(page):
    return [row["lot"]["name"] for row in page["lots"]]


def test_what_is_typed_is_read_as_a_sheet_a_name_and_a_date():
    assert [sheet(t) for t in (" mi 2520 ", "se 22 x d i", "INOM SE-22-X-D-I")] == [
        "2520", "SE22XDI", "SE22XDI",
    ]  # fmt: skip
    assert plain("  Piracanjúba: FOTO_12 ") == "piracanjuba foto 12"
    assert search(None) is search(" , ") is None
    typed = ["27/12/2026", "12/2026", "2026", "2026-12"]
    typed += ["31/02/2026", "2336", "13/2026", "foto 2026"]
    periods = {t: search(t).period for t in typed}
    starts = {t: p and p.start for t, p in periods.items()}
    assert starts == {"27/12/2026": "2026-12-27", "12/2026": "2026-12", "2026": "2026",
                      "2026-12": "2026-12", "31/02/2026": None, "2336": None, "13/2026": None,
                      "foto 2026": None}  # fmt: skip
    assert periods["27/12/2026"].until - periods["27/12/2026"].since == timedelta(days=1)
    assert periods["12/2026"].until.year == 2027 and periods["12/2026"].until.month == 1
    for wrong in ("x" * 121, "a\0"):
        with pytest.raises(LotError, match="invalid_input"):
            search(wrong)


def test_the_history_has_the_lots_of_each_person_and_the_administrator_sees_all(desk, past, ended):
    first, folder = ended("Lote 1", when=datetime(2026, 12, 1, tzinfo=UTC))
    other, moved = ended("Lote 1", desk.ana, desk.other, when=datetime(2026, 12, 2, tzinfo=UTC))
    desk.create(name="Lote 2")  # one that waits is not history
    (mine,) = past.page(desk.raphael, None, None)["lots"]
    assert mine["lot"]["id"] == first and mine["path"] == str(folder / "entrega")
    assert mine["project"].name == "Campo Grande" and mine["project"].changes
    assert mine["found"] == {"georeferenced": 2, "others": 1, "outline": [RING],
                             "sheets": ["2336"], "inom": ["SE-22-X-D-I"]}  # fmt: skip
    moved.rename(moved.with_name("outra"))
    seen = {row["lot"]["id"]: row for row in past.page(desk.ana, None, None)["lots"]}
    assert set(seen) == {first, other}
    assert seen[other]["project"].opens and not seen[first]["project"].opens
    assert not seen[first]["project"].changes
    assert seen[other]["missing"] and seen[other]["found"] is None  # it went before any look
    with pytest.raises(Denied):
        past.page(uuid.uuid4(), None, None)


def test_one_field_finds_by_sheet_photo_project_lot_and_date(desk, past, ended):
    ended("Lote 1", photos=("PIR_001", "pir_002", "x"), when=datetime(2026, 11, 3, 12, tzinfo=UTC),
          date="1964-08-07")  # fmt: skip
    ended("Lote 2", photos=("cg_10", "cg_11", "y"), mi="2520",
          when=datetime(2026, 12, 27, 12, tzinfo=UTC))  # fmt: skip
    ended("Lote 1", desk.ana, desk.other, photos=("secreta_1", "z"), mi="2520",
          when=datetime(2026, 12, 28, 12, tzinfo=UTC))  # fmt: skip
    past.page(desk.ana, None, None)  # copied to the database, which is what is searched

    def found(text, who=desk.raphael):
        return _names(past.page(who, text, None))

    assert found(None) == found("") == ["Lote 2", "Lote 1"]
    assert found("mi 2336") == found("se 22 x d i") == found("SE-22-X-D-I") == ["Lote 1"]
    assert found("se22x") == ["Lote 1"] and found("233") == [] and found("SE2") == []
    assert found("pir_002") == found("Pir 0") == ["Lote 1"]
    assert found("campo GRANDE, lote 2") == ["Lote 2"] and found("campo") == ["Lote 2", "Lote 1"]
    assert found("27/12/2026") == ["Lote 2"] and found("11/2026") == ["Lote 1"]
    assert found("2026") == ["Lote 2", "Lote 1"]
    assert found("07/08/1964") == found("1964") == ["Lote 1"]  # the day of the photo
    assert found("%") == ["Lote 2", "Lote 1"] and found("nada") == [] and found("' OR 1=1") == []
    (row,) = past.page(desk.raphael, "pir", None)["lots"]
    assert row["lot"]["matched"] == ["PIR_001", "pir_002"]
    # the administrator finds the lot of someone else by its place, and never by its photos
    assert found("campo grande", desk.ana) == ["Lote 2", "Lote 1"]
    assert found("pir_002", desk.ana) == [] and found("secreta", desk.ana) == ["Lote 1"]
    assert found("secreta") == []


def test_server_pagination_filter_stream_export(desk, past, ended):
    """REQ-SCL-002: the server searches, pages and sends the list; the browser never has it all."""
    now = datetime(2026, 12, 1, tzinfo=UTC)
    for k in range(5):  # two of them ended at the very same time
        ended(f"Lote {k}", mi="2520" if k == 4 else "2336", when=now + timedelta(days=min(k, 3)))
    past.page(desk.raphael, None, None)
    seen, cursor, pages = [], None, 0
    while True:
        page = past.page(desk.raphael, "2336", cursor, 2)
        assert page["total"] == 4 and len(page["lots"]) <= 2
        seen, cursor, pages = seen + _names(page), page["next"], pages + 1
        if cursor is None:
            break
    assert seen == ["Lote 3", "Lote 2", "Lote 1", "Lote 0"] and pages == 2
    whole = _names(past.page(desk.raphael, None, None))
    first = past.page(desk.raphael, None, None, 1)
    rest = past.page(desk.raphael, None, first["next"], 100)
    assert _names(first) + _names(rest) == whole and len(whole) == 5
    for cursor, limit in (("x", 1), ("é", 1), ("MjAyNi0xMi0wMSB4", 1), (None, 0), (None, 101)):
        with pytest.raises(LotError, match="invalid_input"):
            past.page(desk.raphael, None, cursor, limit)
    # sent piece by piece: nothing of a lot is read before the one before it was taken
    lots = past.listed(desk.raphael, "2336")
    taken = []
    sent = table.table(taken.append(row["lot"]["name"]) or row for row in lots)
    next(sent), next(sent)
    assert taken == ["Lote 3"]
    assert sum(1 for _ in sent) == 3 and len(taken) == 4
    with pytest.raises(Denied):  # said at once, and not in the middle of a file
        past.listed(uuid.uuid4(), None)


def _rows(past, who, text=None):
    data = b"".join(table.table(past.listed(who, text)))
    assert data.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))


def test_the_list_has_every_photo_a_person_may_see(desk, past, ended):
    lot, folder = ended("=1+1", photos=("a", "b", "c"), date="1964-08-07")
    with desk.uow() as store:
        said = {"photo": "b", "decision": "refused", "reviewer": "Raphael"}
        by = {"decided_by": desk.raphael, "verdict_sha256": "0" * 64}
        store.review({"lot_id": lot, **said, **by})
    a, b, c = _rows(past, desk.raphael)
    assert (a["Lote"], a["Situação"], a["Data da foto"]) == ("'=1+1", "para revisar", "1964-08-07")
    assert (a["Erro típico (m)"], a["Lugar"]) == ("12,5", "provável")
    assert float(a["Longitude"].replace(",", ".")) == pytest.approx(-49.0, abs=0.01)
    assert a["Arquivo"] == str(folder / "entrega/georreferenciadas/a.tif")
    assert (b["Situação"], b["Revisão"]) == ("recusada", "recusada por Raphael")
    assert (c["Situação"], c["Longitude"], c["Arquivo"]) == ("sem georreferência", "", "")
    # the administrator has the lot of someone else in one line, without its photos
    (alone,) = _rows(past, desk.ana)
    assert alone["Folhas MI do lote"] == "2336" and alone["Foto"] == ""
    shutil.rmtree(folder)  # what was kept is still in the list
    assert [r["Pasta no lugar"] for r in _rows(past, desk.raphael)] == ["não"] * 3
    made = []

    def draw(path, lots):
        made.extend([path, lots])
        path.write_bytes(b"x")

    sent = b"".join(_geopackage(past.listed(desk.raphael, None), draw))
    path, (one,) = made
    assert sent == b"x" and not path.parent.exists()  # the file does not stay on the server
    assert one["outline"] == [RING] and [p["foto"] for p in one["photos"]] == ["a", "b"]
    (hidden,) = [drawn(r) for r in past.listed(desk.ana, None)]
    assert hidden["photos"] == [] and hidden["folhas_mi"] == "2336"


def _key():
    return uuid.uuid4().hex


def test_a_moved_folder_is_taken_when_it_is_the_one_of_the_lot(desk, past, ended, moves):
    lot, folder = ended("Lote 1")
    other, _ = ended("Lote 2")
    past.page(desk.raphael, None, None)
    new = desk.around.output / "guardados/meu lote"
    given = {"address": str(new)}
    with pytest.raises(LotError, match="transition_not_allowed"):  # it is where it should be
        moves.move(desk.raphael, lot, _key(), given)
    new.parent.mkdir()
    folder.rename(new)
    (new / "entrega/anotações.txt").write_text("o que a pessoa põe na pasta não atrapalha")
    before = {p: p.stat().st_mtime_ns for p in new.rglob("*")}
    for wrong in (new.with_name("não existe"), new.parent, desk.around.output / other.hex):
        with pytest.raises(LotError, match="folder_not_of_lot"):
            moves.move(desk.raphael, lot, _key(), {"address": str(wrong)})
    with pytest.raises(LotError, match="invalid_input"):
        moves.move(desk.raphael, lot, _key(), {})
    with pytest.raises(Denied):
        moves.move(desk.ana, lot, _key(), given)
    key = _key()
    # the folder inside it is as good as an answer
    chosen = {"address": str(new / "entrega")}
    assert moves.move(desk.raphael, lot, key, chosen) == new
    assert moves.move(desk.raphael, lot, key, chosen) == new  # the same order again
    (row,) = [r for r in past.page(desk.raphael, None, None)["lots"] if r["lot"]["id"] == lot]
    assert not row["missing"] and row["path"] == str(new / "entrega")
    with desk.uow() as store:
        assert store.kept_photos(lot)[0]["facts"]["path"].startswith(str(new))
        moved = store.get(lot)
    assert {p: p.stat().st_mtime_ns for p in new.rglob("*")} == before  # nothing was changed
    assert not removing.remove(moved, []) and new.is_dir()  # it is the person's now


@pytest.mark.parametrize("how", ["changed", "missing", "outside"])
def test_a_folder_that_is_not_what_was_delivered_is_refused(desk, ended, moves, how):
    lot, folder = ended("Lote 1")
    new = desk.around.output / "nova"
    folder.rename(new)
    photo = new / "entrega/georreferenciadas/a.tif"
    if how == "changed":  # the same size
        photo.write_bytes(b"z" * photo.stat().st_size)
    elif how == "missing":
        photo.unlink()
    else:
        photo.rename(desk.around.output / "fora.tif")
        photo.symlink_to(desk.around.output / "fora.tif")
    with pytest.raises(LotError) as refused:
        moves.move(desk.raphael, lot, _key(), {"address": str(new)})
    assert refused.value.detail == "folder_changed:georreferenciadas/a.tif"
    assert refused.value.public == "lot_refused"
    with desk.uow() as store:
        assert store.get(lot)["output_path"] == str(folder)
