"""EPIC-070 (ADR-092): the same photograph in more than one lot, and which result counts."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.lots import delivery, output
from dsgeorref.contexts.job_orchestration.adapters.lots.comparing_http import comparison_view
from dsgeorref.contexts.job_orchestration.adapters.lots.process import ROOT
from dsgeorref.contexts.job_orchestration.adapters.lots.results_http import current_view
from dsgeorref.contexts.job_orchestration.application.lots.comparing import PhotoComparison
from dsgeorref.contexts.job_orchestration.application.lots.keeping import LotKeeper
from dsgeorref.contexts.job_orchestration.application.lots.removal import Removal
from dsgeorref.contexts.job_orchestration.domain.lots import current
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError

PROFILE = ROOT / "infra/result-profiles/resultado-vigente-0.1.0.json"
DAY = datetime(2026, 12, 27, tzinfo=UTC)


def _write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def _sha(name):
    return uuid.uuid5(uuid.NAMESPACE_URL, name).hex * 2


def _deliver(folder, photos):
    """`photos`: name -> (photograph, verdict, error)."""
    rows = [{"name": n, "reason": None, "original": {"file": f"{n}.TIF", "path": None},
             "georeferenced": {"file": f"georreferenciadas/{n}.tif"}} for n in photos]  # fmt: skip
    summary = {"georeferenced": len(rows), "not_georeferenced": 0}
    _write(folder / "entrega/fotos.json",
           {"schema_version": "1.1.0", "photos": rows, "summary": summary})  # fmt: skip
    west = -49.0
    features = [
        {"properties": {"name": n, "verdict": verdict, "p50_m": error, "p95_m": error * 2},
         "geometry": {"coordinates": [[[west, -17], [west + 0.1, -17], [west + 0.1, -16.9],
                                       [west, -16.9], [west, -17]]]}}
        for n, (_, verdict, error) in photos.items()
    ]  # fmt: skip
    _write(folder / "entrega/fotos.geojson", {"features": features})

    def made(name):
        return _sha(f"{folder}{name}{photos[name][2]}")

    files = [{"name": r["georeferenced"]["file"], "bytes": 1, "sha256": made(r["name"])}
             for r in rows]  # fmt: skip
    _write(folder / "entrega/pacote.json", {"schema_version": "1.1.0", "files": files})
    for n, (photograph, _, _) in photos.items():
        _write(folder / f"entrega/relatorios/{n}_georref.provenance.json", {
            "schema_version": "1.0.0", "policies": [],
            "inputs": [{"role": "target", "name": f"{n}.TIF", "sha256": _sha(photograph)}],
            "activity": {"ended_at": "2026-12-29T03:01:00Z",
                         "runner": {"model": None, "libraries": {}}}})  # fmt: skip


@pytest.fixture
def same(desk):
    keeper = LotKeeper(desk.uow, delivery, output.photos)
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    found = PhotoComparison(desk.uow, desk.access, keeper, lambda _who: "Cap Perrut",
                            current.parse_profile(profile))  # fmt: skip
    desk.access.may[desk.raphael, desk.project].update({"lot:review", "lot:delete"})
    begun = []

    def ended(name, photos, **into):
        row = desk.create(name=name, **into)
        folder = desk.around.output / name
        _deliver(folder, photos)
        when = DAY + timedelta(days=len(begun))
        with desk.uow() as store:
            lot = store.update(store.get(row["id"], lock=True),
                               {"state": "running", "started_at": when,
                                "output_path": str(folder)})  # fmt: skip
            lot = store.update(lot, {"state": "succeeded", "finished_at": when})
        begun.append(lot)
        keeper.lot(lot["id"])
        return lot

    found_by = {"comparison": found, "ended": ended, "keeper": keeper}
    return type("Same", (), found_by | {"desk": desk})


def _review(desk, lot, photo, decision):
    with desk.uow() as store:
        store.review({"lot_id": lot["id"], "photo": photo, "decision": decision,
                      "decided_by": desk.raphael, "reviewer": "Cap Perrut",
                      "verdict_sha256": _sha("v")})  # fmt: skip


def _choose(same, lot, photo, *, chosen=True, seen=None, key=None, who=None):
    given = {"photo": photo, "chosen": chosen, "seen": seen}
    person = who or same.desk.raphael
    return same.comparison.choose(person, lot["id"], key or uuid.uuid4().hex, given)


def _which(same, lot):
    return {n: (m["lot_name"], m["why"]) for n, m in same.comparison.marks(lot).items()}


def test_the_rule_is_the_best_one_and_not_the_last():
    ids = [uuid.UUID(int=k) for k in range(1, 5)]

    def one(k, standing, error, missing=False):
        return current.Result(ids[k], "a", standing, error, DAY + timedelta(days=k), missing)

    def best(*results, chosen=None):
        found, why = current.best(results, chosen, 1.0)
        return found and ids.index(found.lot_id), why

    assert best(one(0, "review", 9.0)) == (0, "only")
    assert best(one(0, "accepted", 40.0), one(1, "approved", 20.0)) == (0, "verdict")
    assert best(one(0, "approved", 40.0), one(1, "review", 20.0)) == (0, "verdict")
    assert best(one(0, "review", 31.5), one(1, "review", 33.6)) == (0, "error")
    assert best(one(0, "review", 43.1), one(1, "review", 34.8)) == (1, "error")
    assert best(one(0, "accepted", 27.5), one(1, "accepted", 27.6)) == (1, "recent")
    assert best(one(0, "accepted", 27.0), one(1, "accepted", 28.0)) == (1, "recent")  # 1 m: same
    assert best(one(0, "accepted", None), one(1, "accepted", 50.0)) == (1, "error")
    assert best(one(0, "accepted", None), one(1, "accepted", None)) == (1, "recent")
    # a refused one never counts, and one without its folder only when there is no other
    assert best(one(0, "refused", 1.0), one(1, "review", 50.0)) == (1, "verdict")
    assert best(one(0, "refused", 1.0), one(1, "refused", 2.0)) == (None, "none")
    assert best(one(0, "accepted", 20.0, True), one(1, "review", 50.0)) == (1, "folder")
    assert best(one(0, "accepted", 20.0, True), one(1, "accepted", 50.0, True)) == (0, "error")
    # a person has the last word, unless that one was refused or is not there any more
    both = one(0, "accepted", 20.0), one(1, "review", 50.0)
    assert best(*both, chosen=(ids[1], "a")) == (1, "chosen")
    assert best(*both, chosen=(ids[3], "a")) == (0, "verdict")
    assert best(both[0], one(1, "refused", 50.0), chosen=(ids[1], "a")) == (0, "verdict")


def test_the_profile_is_read_whole_or_refused():
    document = json.loads(PROFILE.read_text(encoding="utf-8"))
    assert current.parse_profile(document) == 1.0
    for changed in ({"same_within_m": True}, {"same_within_m": -1}, {"schema_version": "2.0.0"},
                    {"more": 1}):  # fmt: skip
        with pytest.raises(ValueError, match=r"perfil|same_within_m"):
            current.parse_profile(document | changed)


def test_immutable_snapshots_current_view_historical_metrics(same):
    """REQ-EPIC-070: what each processing made stays as it was, and for each photograph one
    result of the project is the one that counts."""
    desk = same.desk
    first = same.ended(
        "Lote 1",
        {
            "3841": ("x", "reviewable", 43.1),
            "5537": ("y", "reviewable", 31.6),
            "3839": ("z", "accepted", 27.5),
            "so": ("w", "accepted", 20.0),
        },
    )
    assert same.comparison.marks(first) == {}  # nothing to compare yet
    # the same photographs under other names
    second = same.ended(
        "Lote 2",
        {
            "foto-3841": ("x", "reviewable", 34.8),
            "5537": ("y", "reviewable", 33.6),
            "3839": ("z", "accepted", 27.6),
        },
    )
    assert _which(same, first) == {"3841": ("Lote 2", "error"), "5537": ("Lote 1", "error"),
                                   "3839": ("Lote 2", "recent")}  # fmt: skip
    mark = current_view(same.comparison.marks(first)["3841"])
    assert mark == {"isCurrent": False, "why": "error", "total": 2, "lotId": str(second["id"]),
                    "lotName": "Lote 2", "photo": "foto-3841"}  # fmt: skip
    _review(desk, second, "foto-3841", "refused")
    assert _which(same, first)["3841"] == ("Lote 1", "verdict")
    # the lot is made again in the same folder: one more line, and the first is as it was
    _deliver(desk.around.output / "Lote 1", {"3841": ("x", "accepted", 25.0)})
    same.keeper.lot(first["id"])
    same.keeper.lot(first["id"])  # nothing changed: nothing is added
    told = comparison_view(same.comparison.photo(desk.raphael, first["id"], "3841"))
    past = [(e["kind"], e["lotName"], e["errorMeters"]) for e in told["history"]]
    assert past == [("processed", "Lote 1", 43.1), ("processed", "Lote 2", 34.8),
                    ("refused", "Lote 2", None), ("processed", "Lote 1", 25.0)]  # fmt: skip
    made = [e["fileSha256"] for e in told["history"] if e["kind"] == "processed"]
    assert len(set(made)) == 3 and None not in made
    assert [(r["lotName"], r["isCurrent"], r["standing"]) for r in told["results"]] == [
        ("Lote 1", True, "accepted"), ("Lote 2", False, "refused")]  # fmt: skip
    for change in (
        "UPDATE jobs.photo_results SET state = 'ready'",
        "DELETE FROM jobs.photo_results",
    ):
        with psycopg.connect(desk.dsn) as c, pytest.raises(psycopg.errors.CheckViolation):
            c.execute(change)


def test_only_the_same_photograph_of_the_same_project_is_compared(same):
    desk = same.desk
    desk.access.may[desk.raphael, desk.other] = {"lot:create", "lot:read"}
    first = same.ended("Lote 1", {"a": ("x", "accepted", 30.0)})
    same.ended("Lote 2", {"a": ("outra", "accepted", 10.0)})  # the same name, another photograph
    same.ended("Lote 3", {"a": ("x", "accepted", 10.0)}, into=desk.other)
    assert same.comparison.marks(first) == {}
    told = comparison_view(same.comparison.photo(desk.raphael, first["id"], "a"))
    assert told["why"] == "only" and len(told["results"]) == 1 and told["choice"] is None
    with pytest.raises(LotError, match="lot_not_found"):
        same.comparison.photo(desk.raphael, first["id"], "b")
    with pytest.raises(Denied):
        same.comparison.photo(desk.ana, first["id"], "a")


def test_a_person_has_the_last_word_and_may_take_it_back(same):
    desk = same.desk
    first = same.ended("Lote 1", {"a": ("x", "accepted", 40.0)})
    with pytest.raises(LotError, match="not_choosable"):
        _choose(same, first, "a")  # there is no other
    second = same.ended("Lote 2", {"a": ("x", "accepted", 30.0)})
    key = uuid.uuid4().hex
    told = comparison_view(_choose(same, first, "a", key=key))
    assert told["why"] == "chosen" and told["choice"]["by"] == "Cap Perrut"
    assert _which(same, second) == {"a": ("Lote 1", "chosen")}
    _choose(same, first, "a", key=key)  # the same click that arrived twice
    with pytest.raises(LotError, match="choice_changed"):
        _choose(same, second, "a")  # who did not see that there was a choice
    third = same.ended("Lote 3", {"a": ("x", "accepted", 5.0)})
    assert _which(same, third) == {"a": ("Lote 1", "chosen")}  # it holds for what comes later
    seen = told["choice"]["number"]
    told = comparison_view(_choose(same, first, "a", chosen=False, seen=seen))
    assert told["why"] == "error" and not told["choice"]["chosen"]
    assert [e["kind"] for e in told["history"]] == ["processed"] * 2 + [
        "chosen",
        "processed",
        "released",
    ]
    _review(desk, second, "a", "approved")
    desk.access.may[desk.ana, desk.project] = {"lot:read"}
    with pytest.raises(Denied):
        _choose(same, first, "a", who=desk.ana, seen=told["choice"]["number"])


def test_a_refused_one_is_not_chosen(same):
    first = same.ended("Lote 1", {"a": ("x", "reviewable", 30.0)})
    same.ended("Lote 2", {"a": ("x", "reviewable", 50.0)})
    _review(same.desk, first, "a", "refused")
    with pytest.raises(LotError, match="not_choosable"):
        _choose(same, first, "a")


def test_how_far_apart_two_results_put_the_photo():
    here = [-49.0, -17.0, -48.9, -16.9]
    assert current.apart(here, here) == 0.0
    north = [here[0], here[1] + 0.001, here[2], here[3] + 0.001]
    assert current.apart(here, north) == pytest.approx(111.3, abs=0.1)
    assert current.apart(here, None) is None


def test_no_file_is_touched_and_when_a_lot_leaves_the_other_counts(same, tmp_path):
    desk = same.desk
    first = same.ended("Lote 1", {"a": ("x", "accepted", 40.0)})
    second = same.ended("Lote 2", {"a": ("x", "accepted", 30.0)})
    files = {p: p.read_bytes() for p in desk.around.output.rglob("*") if p.is_file()}
    _choose(same, second, "a")
    same.comparison.photo(desk.raphael, first["id"], "a")
    assert {p: p.read_bytes() for p in desk.around.output.rglob("*") if p.is_file()} == files
    # its folder is gone: it is still told, and counts only without another
    _choose(same, first, "a", chosen=False, seen=_seen(same, first))
    (desk.around.output / "Lote 2").rename(tmp_path / "longe")
    assert _which(same, first) == {"a": ("Lote 1", "folder")}
    (tmp_path / "longe").rename(desk.around.output / "Lote 2")
    removal = Removal(desk.uow, desk.access, lambda _o: 0, lambda _l, _p: True)
    removal.lot(desk.raphael, second["id"], files=False)
    assert same.comparison.marks(first) == {}
    told = same.comparison.photo(desk.raphael, first["id"], "a")
    assert (
        told["why"] == "only"
        and told["choice"]
        and {e["lot_name"] for e in told["history"]} == {"Lote 1"}
    )
    with psycopg.connect(desk.dsn) as c:  # the history of a deleted lot goes with it
        assert c.execute("SELECT DISTINCT lot_id FROM jobs.photo_results").fetchall() == [
            (first["id"],)]  # fmt: skip


def _seen(same, lot):
    return same.comparison.photo(same.desk.raphael, lot["id"], "a")["choice"]["number"]
