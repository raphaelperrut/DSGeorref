"""EPIC-018 Lote 2: admission window, pause and per-item cancellation (REQ-BEX-002/007/008).

On a real PostgreSQL: a batch keeps at most its window of items open, admits the next
item in plan order when one ends, pauses without a new state and cancels one image
without stopping the others.
"""

import json
import time
import uuid

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.invariants import Invariants
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import batch_profile
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.service import Jobs
from dsgeorref.contexts.job_orchestration.domain.jobs.batch import BatchProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    JobError,
    Plan,
    UnitSpec,
)

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def batch(plans, images, stages=2):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(f"test.s{stage}", f"plan://{plan_id}/{image}/{stage}", "standard", item=image)
        for image in images
        for stage in range(stages)
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return plan_id


@pytest.fixture
def window(service):
    """Jobs with a window of 2 items, on the same database and plan stand-in."""
    _jobs, plans, dsn = service
    return Jobs(PostgresJobsUnitOfWork(dsn), plans, BatchProfile(2)), plans, dsn


def items(dsn, job_id):
    return sql(
        dsn,
        "SELECT key, state, admitted_at IS NOT NULL, cancel_requested_at IS NOT NULL "
        "FROM jobs.items WHERE job_id = %s ORDER BY position",
        (job_id,),
    )


def where(lease, dsn):
    return sql(
        dsn,
        "SELECT i.key, u.stage FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
        "WHERE u.id = %s",
        (lease.unit_id,),
    )[0]


def events(dsn, job_id, kind):
    rows = sql(
        dsn,
        "SELECT payload FROM jobs.job_events WHERE job_id = %s AND type = %s ORDER BY sequence",
        (job_id, kind),
    )
    return [row[0] for row in rows]


def clean(dsn):
    report = Invariants(PostgresJobsUnitOfWork(dsn), max_attempts=3).run()
    assert report["ok"], {k: v for k, v in report["checks"].items() if v["violations"]}


def busy(dsn, job_id):
    return sql(
        dsn,
        "SELECT count(*) FROM jobs.items WHERE job_id = %s AND admitted_at IS NOT NULL "
        "AND state IN ('pending', 'running')",
        (job_id,),
    )[0][0]


# Window -------------------------------------------------------------------------------------


def test_req_bex_008_only_the_window_is_admitted_and_offered(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("window"), batch(plans, "abcde"), "worker")
    assert [(k, adm) for k, _s, adm, _c in items(dsn, job["id"])] == [
        ("a", True),
        ("b", True),
        ("c", False),
        ("d", False),
        ("e", False),
    ]
    ready = sql(
        dsn,
        "SELECT count(*) FROM jobs.outbox WHERE kind = 'TaskReady' AND aggregate_id = %s",
        (job["id"],),
    )
    assert ready == [(2,)]  # the broker sees two tasks, not ten
    waiting = sql(
        dsn,
        "SELECT u.state FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
        "WHERE i.job_id = %s AND i.admitted_at IS NULL",
        (job["id"],),
    )
    assert {state for (state,) in waiting} == {"blocked"}
    clean(dsn)


def test_req_sch_002_a_finished_image_admits_the_next_one_in_plan_order(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("order"), batch(plans, "abcde"), "direct")
    ran = []
    while (lease := engine.acquire()) is not None:
        ran.append(where(lease, dsn))
        assert busy(dsn, job["id"]) <= 2
        engine.succeed(lease, f"artifacts://{ran[-1][0]}/{ran[-1][1]}")
        clean(dsn)
    assert jobs.get(job["id"])["state"] == "succeeded"
    assert [event["key"] for event in events(dsn, job["id"], "ItemAdmitted")] == ["c", "d", "e"]
    # Images enter in plan order; c starts only after a or b ended.
    assert ran.index(("c", 0)) > min(ran.index(("a", 1)), ran.index(("b", 1)))


def test_a_failed_image_frees_its_slot(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("slot"), batch(plans, "abc"), "direct")
    lease = engine.acquire()
    assert where(lease, dsn) == ("a", 0)
    engine.fail(lease, "permanent", "a_bad")
    assert items(dsn, job["id"])[2][:3] == ("c", "pending", True)
    clean(dsn)


# Pause --------------------------------------------------------------------------------------


def test_pause_starts_nothing_new_but_lets_running_stages_finish(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("pause"), batch(plans, "abc"), "direct")
    running = engine.acquire()
    paused = jobs.pause(ACTOR, job["id"], key("pause"))
    assert paused["paused"] is True and paused["state"] == "running"
    assert engine.acquire() is None  # b0 is pending but nothing starts
    engine.succeed(running, "artifacts://a/0")  # the running stage still finishes
    assert engine.acquire() is None  # its next stage waits too
    assert items(dsn, job["id"])[2][2] is False  # and nothing is admitted
    clean(dsn)
    jobs.resume(ACTOR, job["id"], key("unpause"))
    assert [e["state"] for e in events(dsn, job["id"], "JobUnpaused")] == ["running"]
    ran = []
    while (lease := engine.acquire()) is not None:
        ran.append(where(lease, dsn))
        engine.succeed(lease, "artifacts://x")
    assert sorted(ran) == [("a", 1), ("b", 0), ("b", 1), ("c", 0), ("c", 1)]
    assert jobs.get(job["id"])["state"] == "succeeded"
    clean(dsn)


def test_pause_in_worker_mode_offers_nothing_until_unpaused(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("wpause"), batch(plans, "ab"), "worker")
    offered = sql(
        dsn,
        "SELECT payload FROM jobs.outbox WHERE kind = 'TaskReady' AND aggregate_id = %s",
        (job["id"],),
    )
    lease = engine.claim(offered[0][0])
    jobs.pause(ACTOR, job["id"], key("wpause"))
    assert engine.claim(offered[1][0]) is None  # a delivery during the pause is dropped
    engine.succeed(lease, "artifacts://a/0")
    count = "SELECT count(*) FROM jobs.outbox WHERE kind = 'TaskReady' AND aggregate_id = %s"
    assert sql(dsn, count, (job["id"],)) == [(2,)]  # a1 released, not offered
    jobs.resume(ACTOR, job["id"], key("wunpause"))
    assert sql(dsn, count, (job["id"],)) == [(4,)]  # a1 and b0 offered again
    clean(dsn)


@pytest.mark.parametrize("when", ["terminal", "twice", "cancelled"])
def test_pause_is_refused_unless_the_job_is_open_and_running(window, engine, when):
    jobs, plans, _dsn = window
    job = jobs.create(ACTOR, PROJECT, key("refuse"), batch(plans, "a", stages=1), "direct")
    if when == "terminal":
        engine.succeed(engine.acquire(), "artifacts://a")
    elif when == "twice":
        jobs.pause(ACTOR, job["id"], key("first"))
    else:
        jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    with pytest.raises(JobError) as error:
        jobs.pause(ACTOR, job["id"], key("again"))
    assert error.value.code == "transition_not_allowed"


def test_pause_with_the_same_key_replays(window):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("replay"), batch(plans, "ab"), "direct")
    same = key("same")
    first = jobs.pause(ACTOR, job["id"], same)
    assert jobs.pause(ACTOR, job["id"], same)["revision"] == first["revision"]
    assert len(events(dsn, job["id"], "JobPaused")) == 1


def test_cancelling_a_paused_job_ends_the_pause(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("pc"), batch(plans, "abc"), "direct")
    running = engine.acquire()
    jobs.pause(ACTOR, job["id"], key("pc"))
    jobs.request_cancel(ACTOR, job["id"], key("pc"))
    assert engine.heartbeat(running) is True
    engine.stop(running)
    final = jobs.get(job["id"])
    assert final["state"] == "cancelled" and final["paused"] is False
    clean(dsn)


def test_a_batch_that_ends_while_paused_is_no_longer_paused(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("ends"), batch(plans, "a", stages=1), "direct")
    lease = engine.acquire()
    jobs.pause(ACTOR, job["id"], key("ends"))
    engine.succeed(lease, "artifacts://a")
    final = jobs.get(job["id"])
    assert final["state"] == "succeeded" and final["paused"] is False
    clean(dsn)


# Per-item cancellation ----------------------------------------------------------------------


def test_req_bex_007_cancelling_a_waiting_image_skips_it(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("skip"), batch(plans, "abcd"), "direct")
    c = sql(dsn, "SELECT id FROM jobs.items WHERE job_id = %s AND key = 'c'", (job["id"],))[0][0]
    jobs.cancel_item(ACTOR, job["id"], c, key("skip"))
    assert items(dsn, job["id"])[2] == ("c", "cancelled", False, True)
    while (lease := engine.acquire()) is not None:
        assert where(lease, dsn)[0] != "c"
        engine.succeed(lease, "artifacts://x")
    assert [e["key"] for e in events(dsn, job["id"], "ItemAdmitted")] == ["d"]
    assert jobs.get(job["id"])["state"] == "partial"
    clean(dsn)


def test_cancelling_a_running_image_stops_it_at_its_safe_point(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("stop"), batch(plans, "abc"), "direct")
    a0 = engine.acquire()
    a = sql(dsn, "SELECT id FROM jobs.items WHERE job_id = %s AND key = 'a'", (job["id"],))[0][0]
    jobs.cancel_item(ACTOR, job["id"], a, key("stop"))
    assert engine.heartbeat(a0) is True  # only a stops; the job goes on
    assert jobs.get(job["id"])["cancel_requested"] is False
    engine.stop(a0)
    assert items(dsn, job["id"])[0][:2] == ("a", "cancelled")
    assert items(dsn, job["id"])[2][2] is True  # its slot admitted c
    while (lease := engine.acquire()) is not None:
        engine.succeed(lease, "artifacts://x")
    assert jobs.get(job["id"])["state"] == "partial"
    clean(dsn)


def test_a_retry_of_a_cancelled_image_ends_cancelled(window, engine):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("retry"), batch(plans, "ab"), "direct")
    a0 = engine.acquire()
    a = sql(dsn, "SELECT id FROM jobs.items WHERE job_id = %s AND key = 'a'", (job["id"],))[0][0]
    jobs.cancel_item(ACTOR, job["id"], a, key("retry"))
    engine.fail(a0, "transient", "handler_crashed")
    assert items(dsn, job["id"])[0][:2] == ("a", "cancelled")
    clean(dsn)


def test_an_image_ignoring_its_cancellation_is_contained(window):
    jobs, plans, dsn = window
    fast = Engine(PostgresJobsUnitOfWork(dsn), "worker-c", cancel_timeout=1)
    job = jobs.create(ACTOR, PROJECT, key("contain"), batch(plans, "ab"), "direct")
    stuck = fast.acquire()
    a = sql(dsn, "SELECT id FROM jobs.items WHERE job_id = %s AND key = 'a'", (job["id"],))[0][0]
    jobs.cancel_item(ACTOR, job["id"], a, key("contain"))
    assert fast.contain() == 0  # still inside the containment timeout
    time.sleep(1.2)
    assert fast.contain() == 1
    assert sql(
        dsn, "SELECT state, failure_code FROM jobs.attempts WHERE id = %s", (stuck.attempt_id,)
    ) == [("cancelled", "cancel_timeout")]
    assert items(dsn, job["id"])[0][:2] == ("a", "cancelled")
    clean(dsn)


@pytest.mark.parametrize("which", ["unknown", "other_job", "ended"])
def test_cancel_item_refuses_what_it_cannot_cancel(window, engine, which):
    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("bad"), batch(plans, "ab", stages=1), "direct")
    other = jobs.create(ACTOR, PROJECT, key("other"), batch(plans, "x", stages=1), "direct")
    if which == "unknown":
        target, code = uuid.uuid4(), "item_not_found"
    elif which == "other_job":
        target = sql(dsn, "SELECT id FROM jobs.items WHERE job_id = %s", (other["id"],))[0][0]
        code = "item_not_found"
    else:
        lease = engine.acquire()
        engine.succeed(lease, "artifacts://a")
        target = sql(
            dsn, "SELECT id FROM jobs.items WHERE job_id = %s AND key = 'a'", (job["id"],)
        )[0][0]
        code = "transition_not_allowed"
    with pytest.raises(JobError) as error:
        jobs.cancel_item(ACTOR, job["id"], target, key("bad"))
    assert error.value.code == code


# Profile and schema -------------------------------------------------------------------------


def test_the_window_comes_from_the_versioned_batch_profile(tmp_path):
    assert batch_profile().items_in_flight == 8
    wrong = tmp_path / "batch-profile.json"
    wrong.write_text(json.dumps({"version": "9.9.9", "window": {"items_in_flight": 8}}))
    with pytest.raises(JobError):
        batch_profile(wrong)
    for bad in (0, -1, 257, 1.5, "8", True):
        with pytest.raises(JobError):
            BatchProfile(bad)


def test_the_window_is_fixed_and_a_waiting_item_blocks_the_downgrade(window):
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate

    jobs, plans, dsn = window
    job = jobs.create(ACTOR, PROJECT, key("fixed"), batch(plans, "abc"), "direct")
    with pytest.raises(psycopg.errors.CheckViolation, match="fixed at creation"):
        sql(
            dsn,
            "UPDATE jobs.jobs SET items_in_flight = 9, revision = revision + 1 WHERE id = %s",
            (job["id"],),
        )
    with pytest.raises(Exception, match="waiting or cancelled items exist"):
        migrate(dsn.replace("postgresql://", "postgresql+psycopg://", 1), "downgrade")
