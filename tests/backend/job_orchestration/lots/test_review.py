"""The review of the photos the verifier left for a person (EPIC-035, EPIC-064, ADR-086)."""

import json
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate
from dsgeorref.contexts.job_orchestration.adapters.lots import backdrop, delivery, reviewed
from dsgeorref.contexts.job_orchestration.adapters.lots.output import photos as places
from dsgeorref.contexts.job_orchestration.application.lots import reviewing
from dsgeorref.contexts.job_orchestration.application.lots.keeping import LotKeeper
from dsgeorref.contexts.job_orchestration.application.lots.ports import Server
from dsgeorref.contexts.job_orchestration.application.lots.results import LotResults
from dsgeorref.contexts.job_orchestration.application.lots.reviewing import LotReviews
from dsgeorref.contexts.job_orchestration.domain.lots import review
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

HARD = [{"name": "model_valid", "passed": True}]
NEIGHBOURS = "fotos vizinhas do lote"


def _gate(name, value, accept, reject):
    outcome = "accept" if value <= accept else "review"
    return {"name": name, "value": value, "accept": accept, "reject": reject, "outcome": outcome}


def _verdict(found="reviewable", hard=HARD, gates=()):
    return {"schema_version": "2.0.0", "verdict": found, "hard_gates": hard,
            "review_gates": list(gates)}  # fmt: skip


LOOSE = _gate("transfer_error_p50_m", 58.0, 40.0, 60.0)  # nine tenths of the way
UNEVEN = _gate("coverage_hull", 0.38, 0.4, 0.2) | {"outcome": "review"}  # one tenth
VERDICTS = {
    "a": _verdict("accepted", gates=[_gate("transfer_error_p50_m", 10.0, 40.0, 60.0)]),
    "b": _verdict(gates=[UNEVEN]),
    "c": _verdict(gates=[LOOSE, UNEVEN]),
    "d": _verdict("rejected", [{"name": "min_inliers", "passed": False}]),
    "e": _verdict("accepted"),  # placed by the photos beside it
    "f": _verdict(hard=[{"name": "min_inliers", "passed": False}]),  # a verdict made by hand
}


def _ring(west):
    corners = [(west, -17.0), (west + 0.1, -17.0), (west + 0.1, -17.1), (west, -17.1)]
    return {"type": "Polygon", "coordinates": [[*corners, corners[0]]]}


@pytest.fixture
def lot(desk):
    """A lot that ended, and its use cases; `made` are the times its folder was made again."""
    row = desk.create()
    output = desk.around.output / row["id"].hex
    folder = output / "entrega"
    (folder / "relatorios").mkdir(parents=True)
    photos, features = [], []
    for k, (name, verdict) in enumerate(VERDICTS.items()):
        file = {"file": f"georreferenciadas/{name}.tif", "path": f"/x/{name}.tif"}
        photos.append({"name": name, "georeferenced": file, "reason": None,
                       "original": {"file": f"{name}.TIF", "path": None}})  # fmt: skip
        west = {"e": -49.05 + 0.1, "b": -49.1 + 0.1}.get(name, -48.0 + k)
        beside = NEIGHBOURS if name == "e" else "LT05"
        facts = {"name": name, "verdict": verdict["verdict"], "reference": beside,
                 "neighbours_m": 150.0 if name == "b" else None}  # fmt: skip
        features.append({"properties": facts, "geometry": _ring(west)})
        path = folder / f"relatorios/{name}_georref.sgv-verdict.json"
        path.write_text(json.dumps(verdict), encoding="utf-8")
    table = {"schema_version": "1.1.0", "photos": photos, "summary": {}}
    for name, found in (("fotos.json", table),
                        ("fotos.geojson", {"features": features})):  # fmt: skip
        (folder / name).write_text(json.dumps(found), encoding="utf-8")
    with desk.uow() as store:
        begun = {"state": "running", "started_at": store.now(), "output_path": str(output)}
        now = store.update(store.get(row["id"], lock=True), begun)
        store.update(now, {"state": "succeeded", "finished_at": store.now()})
    desk.access.may[desk.raphael, desk.project].add("lot:review")
    desk.made, desk.works = [], True

    def make(where):
        desk.made.append(where)
        if desk.works:
            (where / "entrega/revisao.json").write_text((where / "revisao.json").read_text())
        return desk.works

    drawn = []
    images = backdrop.OnePhoto(backdrop.Backdrops(lambda asked: drawn.append(asked) or False))
    server = Server({"mosaic": str(output / "nenhum.tif")}, desk.around.root, False)
    folders = reviewed.ReviewedFolders(make, quiet_s=0.05)
    desk.reviews = LotReviews(desk.uow, desk.access, delivery, folders, images, lambda: server,
                              {desk.raphael: "Raphael", desk.ana: "Ana"}.get, 100.0)  # fmt: skip
    desk.results = LotResults(desk.uow, desk.access, delivery, desk.around.names, None,
                              LotKeeper(desk.uow, delivery, places), None,
                              lambda _lot: {})  # fmt: skip
    desk.drawn, desk.output = drawn, output
    return row["id"]


def _decide(desk, lot, photo, decision, seen=None, person=None, key=None):
    given = {"photo": photo, "decision": decision, "seen": seen}
    who = person or desk.raphael
    return desk.reviews.decide(who, lot, key or uuid.uuid4().hex, given)


def _until(told, wanted, seconds=10):
    end = time.monotonic() + seconds
    while (now := told()) != wanted and time.monotonic() < end:
        time.sleep(0.02)
    assert now == wanted


def test_reviewable_gate_and_hard_gate_non_override(desk, lot):
    """REQ-EPIC-035: a person decides only between the limits; a failed gate is nobody's."""
    for name in ("a", "d", "e", "f"):  # accepted, rejected, accepted, a hard gate that failed
        for decision in ("approved", "refused"):
            with pytest.raises(LotError, match="not_reviewable"):
                _decide(desk, lot, name, decision)
    with pytest.raises(LotError, match="not_reviewable"):
        _decide(desk, lot, "ninguem", "approved")
    with pytest.raises(LotError, match="invalid_input"):
        _decide(desk, lot, "b", "accepted")
    before = {p: p.read_bytes() for p in desk.output.glob("entrega/relatorios/*")}
    made = _decide(desk, lot, "b", "approved")
    assert (made["decision"], made["reviewer"]) == ("approved", "Raphael")
    assert {p: p.read_bytes() for p in desk.output.glob("entrega/relatorios/*")} == before
    with psycopg.connect(desk.dsn) as c:
        rows = c.execute("SELECT photo, decision, length(verdict_sha256) FROM jobs.lot_reviews")
        assert rows.fetchall() == [("b", "approved", 64)]


def test_review_queue_explainable_priority_no_bulk_approval(desk, lot):
    """REQ-REV-004: the order says why, and each decision is on one photo."""
    found = desk.reviews.queue(desk.raphael, lot)["photos"]
    assert [p["name"] for p in found] == ["c", "b"]  # the nearest to a rejection first
    assert found[0]["doubts"] == ["loose", "uneven"] and found[0]["urgency"] == 0.9
    assert found[1]["doubts"] == ["far_from_neighbours", "uneven"]
    assert desk.reviews.queue(desk.raphael, lot)["photos"] == found
    given = {"photo": ["b", "c"], "decision": "approved", "seen": None}
    with pytest.raises(LotError, match="not_reviewable"):
        desk.reviews.decide(desk.raphael, lot, uuid.uuid4().hex, given)
    _decide(desk, lot, "c", "approved")
    left = {p["name"]: p["review"] for p in desk.reviews.queue(desk.raphael, lot)["photos"]}
    assert left["b"] is None and left["c"]["decision"] == "approved"


def test_every_gate_of_the_verifier_has_a_reason_people_understand():
    root = Path(review.__file__).resolve().parents[7]
    path = "infra/quality-profiles/official/profiles/sgv-aerofoto-historica@0.3.0.json"
    gates = json.loads((root / path).read_text(encoding="utf-8"))["review"]
    assert set(review.DOUBTS) < set(gates)
    for name, limits in gates.items():
        middle = (limits["accept"] + limits["reject"]) / 2
        gate = {"name": name, "value": middle, "outcome": "review", **limits}
        told = review.doubts({"review_gates": [gate]}, None, 100.0)
        assert told == {"doubts": [review.DOUBTS.get(name, review.BENT)], "urgency": 0.5}


def test_the_last_decision_counts_and_who_did_not_see_it_is_told(desk, lot):
    desk.access.may[desk.ana, desk.project] = {"lot:read", "lot:review"}
    key = uuid.uuid4().hex
    first = _decide(desk, lot, "b", "approved", key=key)
    assert _decide(desk, lot, "b", "approved", key=key) == first  # the same request, once
    with pytest.raises(LotError, match="review_changed"):
        _decide(desk, lot, "b", "refused", person=desk.ana)
    second = _decide(desk, lot, "b", "refused", seen=first["number"], person=desk.ana)
    assert second["number"] > first["number"] and second["reviewer"] == "Ana"
    with psycopg.connect(desk.dsn) as c:
        assert c.execute("SELECT count(*) FROM jobs.lot_reviews").fetchone() == (2,)
        for change in ("UPDATE jobs.lot_reviews SET decision = 'approved'",
                       "DELETE FROM jobs.lot_reviews"):  # fmt: skip
            with pytest.raises(psycopg.errors.CheckViolation), c.transaction():
                c.execute(change)


def test_who_only_sees_the_project_sees_the_queue_and_does_not_decide(desk, lot):
    desk.access.may[desk.ana, desk.project] = {"lot:read"}
    assert len(desk.reviews.queue(desk.ana, lot)["photos"]) == 2
    with pytest.raises(Denied):
        _decide(desk, lot, "b", "approved", person=desk.ana)
    desk.access.may[desk.ana, desk.project] = set()
    for asked in (lambda: desk.reviews.queue(desk.ana, lot),
                  lambda: desk.reviews.ground(desk.ana, lot, "b"),
                  lambda: desk.reviews.ground_image(desk.ana, lot, "b")):  # fmt: skip
        with pytest.raises(Denied):
            asked()


def test_the_result_shows_the_review_at_once_and_who_leaned_on_a_refused_photo(desk, lot):
    first = _decide(desk, lot, "b", "refused")
    photos = {p["name"]: p for p in desk.results.photos(desk.raphael, lot)["photos"]}
    assert (photos["b"]["state"], photos["b"]["reason"]) == ("refused", "refused")
    assert photos["e"]["leans_on"] == ["b"] and photos["e"]["state"] == "ready"
    assert photos["a"]["leans_on"] == [] and photos["c"]["state"] == "review"
    _decide(desk, lot, "b", "approved", seen=first["number"])
    photos = {p["name"]: p for p in desk.results.photos(desk.raphael, lot)["photos"]}
    assert photos["b"]["state"] == "ready" and photos["e"]["leans_on"] == []


def test_the_output_folder_follows_once_for_many_decisions(desk, lot):
    def state():
        return desk.reviews.queue(desk.raphael, lot)["folder"]

    assert state() == "ready"
    _decide(desk, lot, "b", "refused")
    last = _decide(desk, lot, "c", "approved")
    assert state() == "updating"
    _until(state, "ready")
    assert len(desk.made) == 1
    told = json.loads((desk.output / "revisao.json").read_text(encoding="utf-8"))
    assert told["last"] == last["number"] and told["photos"]["b"]["by"] == "Raphael"


def test_a_folder_that_was_not_made_is_told_and_made_later(desk, lot, monkeypatch):
    def state():
        return desk.reviews.queue(desk.raphael, lot)["folder"]

    desk.works = False  # one of its files is open in another program
    _decide(desk, lot, "b", "refused")
    _until(state, "outdated")
    desk.works = True
    assert state() == "outdated"  # not at each look
    monkeypatch.setattr(reviewed, "AGAIN_S", 0.0)
    _until(state, "ready")


def test_the_image_under_a_photo_is_asked_for_its_ground_only(desk, lot):
    (desk.output / "nenhum.tif").write_bytes(b"x")
    found = desk.reviews.ground(desk.raphael, lot, "b")
    assert found == {"image": None, "coming": True}
    _until(lambda: len(desk.drawn), 1)
    asked = desk.drawn[0]
    west, south, east, north = map(float, asked[asked.index("--bounds") + 1 :][:4])
    assert -49.01 < west < -49.0 and -48.9 < east < -48.89 and south < -17.1 < -17.0 < north
    kept = desk.output / "mapa"
    kept.mkdir()
    (kept / "foto-b.jpg").write_bytes(b"jpg")
    drawn = {"bounds": [west, south, east, north], "extent": [1, 2, 3, 4]}
    (kept / "foto-b.json").write_text(json.dumps(drawn), encoding="utf-8")
    assert desk.reviews.ground(desk.raphael, lot, "b")["image"]["extent"] == [1, 2, 3, 4]
    assert desk.reviews.ground_image(desk.raphael, lot, "b").read_bytes() == b"jpg"
    for name in ("a", "../../pedido", ""):
        with pytest.raises(LotError, match="lot_not_found"):
            desk.reviews.ground_image(desk.raphael, lot, name)


def test_the_images_of_the_next_photos_are_made_before_anyone_gets_to_them(desk, lot, monkeypatch):
    (desk.output / "nenhum.tif").write_bytes(b"x")

    def asked():
        return sorted(Path(a[a.index("--out") + 1]).stem for a in list(desk.drawn))

    monkeypatch.setattr(reviewing, "AHEAD", 1)
    desk.reviews.queue(desk.raphael, lot)
    _until(asked, ["foto-c"])  # the first of the queue, and once
    _decide(desk, lot, "c", "approved")
    desk.reviews.queue(desk.raphael, lot)
    desk.reviews.queue(desk.raphael, lot)
    _until(asked, ["foto-b", "foto-c"])


def test_a_decision_is_not_lost_by_going_back_a_version(desk, lot):
    _decide(desk, lot, "b", "approved")
    url = desk.dsn.replace("postgresql://", "postgresql+psycopg://", 1)
    with pytest.raises(Exception, match="downgrade would lose them"):
        migrate(url, "downgrade")


def test_a_lot_of_a_newer_version_is_looked_at_and_not_reviewed(desk, lot):
    """EPIC-105 (ADR-088 D2): nothing is written from what this version does not know whole."""
    path = desk.output / "entrega/fotos.json"
    document = json.loads(path.read_text())
    path.write_text(json.dumps(document | {"schema_version": "1.99.0"}))
    before = {p: p.read_bytes() for p in desk.output.rglob("*") if p.is_file()}
    found = desk.reviews.queue(desk.raphael, lot)
    assert [p["name"] for p in found["photos"]] == ["c", "b"] and found["folder"] == "ready"
    with pytest.raises(LotError, match="format_newer") as refused:
        _decide(desk, lot, "b", "approved")
    assert (refused.value.public, refused.value.detail) == ("lot_refused", "format_newer")
    path.write_text(json.dumps(document | {"schema_version": "2.0.0"}))
    for asked in (lambda: desk.reviews.queue(desk.raphael, lot),
                  lambda: _decide(desk, lot, "b", "approved")):  # fmt: skip
        with pytest.raises(LotError, match="lot_not_found"):
            asked()
    path.write_bytes(before[path])
    assert {p: p.read_bytes() for p in desk.output.rglob("*") if p.is_file()} == before
    assert desk.made == []
    with psycopg.connect(desk.dsn) as c:
        assert c.execute("SELECT count(*) FROM jobs.lot_reviews").fetchone() == (0,)
