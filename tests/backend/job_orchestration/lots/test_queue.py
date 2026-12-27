"""One lot at a time, in order of arrival, seen by everybody (EPIC-113 Lote 3, ADR-081)."""

import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.application.lots.runner import _stages
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError


def _until(desk, lot, check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        with desk.uow() as store:
            now = store.get(lot["id"])
        if check(now):
            return now
        time.sleep(0.05)
    raise AssertionError(now)


def _key():
    return uuid.uuid4().hex


def _next(desk):
    assert desk.scripts.arrived.acquire(timeout=15)
    return desk.scripts.started[-1]


def test_the_lots_run_one_at_a_time_in_order_of_arrival(desk):
    first = desk.create()
    second = desk.create(desk.ana, desk.other, "Lote 1")
    third = desk.create(name="Lote 2")
    assert [x["position"] for x in (first, second, third)] == [1, 2, 3]
    desk.runner()
    lot, server, email, run = _next(desk)
    assert lot["id"] == first["id"] and email == "r@exemplo.br" and server.gpu is True
    assert lot["output_path"].endswith(f"Campo_Grande-{desk.project.hex[-6:]}/Lote_1")
    run.say("=== 1 de 2: onde o lote cai")
    _until(desk, first, lambda x: x["progress"].get("stage") == "mosaic")
    time.sleep(0.3)
    assert len(desk.scripts.started) == 1  # the second waits
    # everybody sees the queue; what is of someone else's project is only a taken place
    ana = desk.lots.queue(desk.ana)
    assert [(p["state"], p["position"]) for p in ana] == [
        ("running", 0),
        ("queued", 1),
        ("queued", 2),
    ]
    assert [p["project_name"] for p in ana] == [None, "Vale do Araguaia", None]
    assert ana[0]["lot"] is None and ana[0]["photos"] is None
    desk.scripts.positioned, desk.scripts.delivered = 5, 4
    run.say("::pronto", code=0)
    done = _until(desk, first, lambda x: x["state"] == "succeeded")
    assert (done["positioned"], done["delivered"]) == (5, 4) and done["process_id"] is None
    assert _next(desk)[0]["id"] == second["id"]
    assert desk.lots.get(desk.raphael, third["id"])["position"] == 1


def test_the_stages_and_the_time_left_follow_what_the_scripts_say(desk):
    lot = desk.create()
    desk.runner()
    run = _next(desk)[3]
    run.say("=== o lote cabe?", "=== 1 de 2: onde o lote cai", "sobreposições: 5/10 pares")
    now = _until(desk, lot, lambda x: x["progress"].get("done") == 5)
    assert now["progress"] == {"stage": "mosaic", "done": 5, "total": 10, "gpu": True}
    shown = desk.lots.get(desk.raphael, lot["id"])
    assert shown["remaining"]["basis"] == "reference"
    assert 600 <= shown["remaining"]["seconds"] <= 630  # six stages of 100 s and 1 s a photo
    run.say("== reference-triage -> x", "triagem loftr: 1000/3055 folhas")
    now = _until(desk, lot, lambda x: x["progress"].get("total") == 3055)
    assert [s["stage"] for s in now["stages"]] == ["mosaic", "search"]
    assert now["stages"][0]["finishedAt"] and not now["stages"][1].get("finishedAt")
    run.say(code=0)
    ended = _until(desk, lot, lambda x: x["state"] == "succeeded")
    assert all(s["finishedAt"] for s in ended["stages"])


def test_the_time_left_comes_from_the_last_lots_when_there_are_some(desk):
    from dsgeorref.contexts.job_orchestration.domain.lots.estimate import Now, Times, remaining
    from dsgeorref.contexts.job_orchestration.domain.lots.stages import STAGES

    start = Times(dict.fromkeys(STAGES, 100.0), {})
    last = [(10, {"mosaic": 20.0, "search": 3000.0, "imagery": 100.0, "matching": 1000.0,
                  "neighbours": 50.0, "output": 10.0})]  # fmt: skip
    found = remaining(20, Now(None, 0.0), last, start)
    # twice the photos, twice the time, except the search, that is always the whole country
    assert found == {"seconds": 40 + 3000 + 200 + 2000 + 100 + 20, "basis": "measured"}
    # inside the search, what was counted decides
    found = remaining(20, Now("search", 600.0, 1000, 3000), last, start)
    assert found["seconds"] == 1200 + 200 + 2000 + 100 + 20
    # late is never negative
    assert remaining(20, Now("output", 9999.0), last, start)["seconds"] == 1
    assert remaining(20, Now(None, 0.0), [(10, {"mosaic": 20.0})], start)["basis"] == "reference"


def test_cancelling_stops_the_running_one_and_the_next_begins(desk):
    first, second = desk.create(), desk.create(name="Lote 2")
    desk.runner()
    run = _next(desk)[3]
    run.say("=== 1 de 2: onde o lote cai")
    key = _key()
    assert desk.lots.cancel(desk.raphael, first["id"], key)["cancel_requested"] is True
    assert desk.lots.cancel(desk.raphael, first["id"], key)["id"] == first["id"]  # asked twice
    assert _until(desk, first, lambda x: x["state"] == "cancelled")["failure_code"] is None
    assert run.code == -15 and _next(desk)[0]["id"] == second["id"]
    # one that waits leaves at once, and can be put back, at the end
    third = desk.create(name="Lote 3")
    fourth = desk.create(name="Lote 4")
    assert desk.lots.cancel(desk.raphael, third["id"], _key())["state"] == "cancelled"
    assert desk.lots.resume(desk.raphael, third["id"], _key())["position"] == 2
    assert desk.lots.get(desk.raphael, fourth["id"])["position"] == 1
    with pytest.raises(LotError, match="transition_not_allowed"):
        desk.lots.resume(desk.raphael, third["id"], _key())


def test_who_may_not_change_the_project_changes_nothing(desk):
    lot = desk.create()
    desk.access.may[(desk.ana, desk.project)] = {"lot:read"}
    assert desk.lots.get(desk.ana, lot["id"])["name"] == "Lote 1"
    for attempt in (
        lambda: desk.lots.cancel(desk.ana, lot["id"], _key()),
        lambda: desk.lots.resume(desk.ana, lot["id"], _key()),
        lambda: desk.create(desk.ana, desk.project, "Outro"),
        lambda: desk.lots.of_project(desk.ana, uuid.uuid4()),
    ):
        with pytest.raises(Denied, match="forbidden"):
            attempt()
    # the administrator stops any lot, even of a project that is not theirs
    boss = uuid.uuid4()
    desk.access.may[(boss, None)] = {"lot_queue:cancel"}
    assert desk.lots.cancel(boss, lot["id"], _key())["state"] == "cancelled"
    assert desk.access.asked[-1] == ("lot_queue:cancel", None, True)


def test_a_lot_that_stops_says_why_and_goes_on_from_the_same_folder(desk):
    lot = desk.create()
    desk.runner()
    first, _server, _email, run = _next(desk)
    run.say("=== 1 de 2: onde o lote cai", "::erro nenhuma CBERS da área pôde ser baixada: rode",
            code=1)  # fmt: skip
    failed = _until(desk, lot, lambda x: x["state"] == "failed")
    assert (
        failed["failure_code"] == "imagery_unavailable"
        and "pôde ser baixada" in failed["failure_text"]
    )
    again = desk.lots.resume(desk.raphael, lot["id"], _key())
    assert again["state"] == "queued" and again["failure_code"] is None
    second, *_rest, run = _next(desk)
    assert second["output_path"] == first["output_path"]
    # the time of a stage done before says nothing to the next estimates
    run.say("=== 1 de 2: onde o lote cai", code=0)
    ended = _until(desk, lot, lambda x: x["state"] == "succeeded")
    assert ended["stages"][0]["again"] is True
    from dsgeorref.contexts.job_orchestration.application.lots.service import history

    assert history([ended]) == [(5, {})]


def test_the_time_of_a_stage_goes_on_from_what_it_had_taken():
    def minute(m):
        return f"2026-12-27T12:{m:02d}:00+00:00"

    before = [{"stage": "mosaic", "startedAt": minute(0), "finishedAt": minute(4), "again": True},
              {"stage": "matching", "startedAt": minute(4), "finishedAt": minute(14),
               "again": True}]  # fmt: skip
    now = _stages(before, "mosaic", minute(30))
    assert _stages(now, "mosaic", minute(31)) is now  # not begun once more at each look
    now = _stages(now, "matching", minute(31))
    # the 4 minutes and the one of now; and the 10 minutes of the matching are still there
    assert [(s["stage"], s["startedAt"]) for s in now] == [
        ("mosaic", minute(26)), ("matching", minute(21))]  # fmt: skip
    assert now[0]["finishedAt"] == minute(31) and "finishedAt" not in now[1]


def test_turning_the_server_off_and_on_goes_on_with_the_same_lot(desk):
    first, second = desk.create(), desk.create(name="Lote 2")
    runner = desk.runner()
    run = _next(desk)[3]
    run.say("=== 1 de 2: onde o lote cai")
    _until(desk, first, lambda x: x["progress"].get("stage") == "mosaic")
    began = time.monotonic()
    runner.stop()
    assert time.monotonic() - began < 10 and run.code == -15
    assert _until(desk, first, lambda x: x["state"] == "queued")["arrival"] == first["arrival"]
    # and when it fell without time to stop anything
    with desk.uow() as store:
        lot = store.get(first["id"], lock=True)
        store.update(lot, {"state": "running", "started_at": store.now(), "process_id": 99})
    desk.runner()
    assert _next(desk)[0]["id"] == first["id"] and desk.scripts.cleared == [first["id"]]
    assert desk.lots.get(desk.raphael, second["id"])["position"] == 1


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ({"folder_entry": "poucas"}, "few_photos"),
        ({"folder_entry": "nada"}, "folder_not_found"),
        ({"name": "  "}, "invalid_input"),
        ({"gsd_m": True}, "invalid_input"),
        ({"gsd_m": float("nan")}, "invalid_input"),
        ({"decade": 1965}, "invalid_input"),
        ({"photo_type": "x"}, "invalid_input"),
        ({"key": "curta"}, "invalid_input"),
    ],
)
def test_what_cannot_run_is_refused_before_the_queue(desk, changed, code):
    with pytest.raises(LotError, match=code):
        desk.create(**changed)
    assert desk.lots.queue(desk.raphael) == []


def test_the_same_order_twice_is_one_lot_and_the_email_is_needed(desk):
    key = _key()
    assert desk.create(key=key)["id"] == desk.create(key=key)["id"]
    with pytest.raises(LotError, match="duplicate"):
        desk.create(key=key, name="Outro")
    with pytest.raises(LotError, match="duplicate"):
        desk.create()  # the name is already of another lot of the project
    desk.around.emails.clear()
    with pytest.raises(LotError, match="inpe_email_missing"):
        desk.create(name="Lote 2")


def test_the_database_refuses_two_running_and_what_never_changes(desk):
    first, second = desk.create(), desk.create(name="Lote 2")
    now = datetime.now(UTC) + timedelta(seconds=1)
    start = "UPDATE jobs.lots SET state='running', started_at=%s, revision=revision+1 WHERE id=%s"
    with psycopg.connect(desk.dsn, autocommit=True) as c:
        c.execute(start, (now, first["id"]))
        with pytest.raises(psycopg.errors.UniqueViolation):
            c.execute(start, (now, second["id"]))
        for wrong in ("gsd_m = 9", "photos_path = '/x'", "created_by = gen_random_uuid()"):
            with pytest.raises(psycopg.errors.CheckViolation):
                c.execute(f"UPDATE jobs.lots SET {wrong}, revision=revision+1 WHERE id=%s",
                          (first["id"],))  # fmt: skip
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("UPDATE jobs.lots SET state='failed', failure_code='x', finished_at=now(),"
                      " revision=revision+1 WHERE id=%s", (second["id"],))  # fmt: skip
