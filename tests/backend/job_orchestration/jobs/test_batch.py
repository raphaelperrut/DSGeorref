"""EPIC-018 Lote 1: a batch is a job of items, each a chain of stages (REQ-BEX-001/003).

On a real PostgreSQL: stages run in order, one item's failure never stops another,
each item keeps its own verdict and the job ends with the outcome of its items.
"""

import uuid

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.invariants import Invariants
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.domain.jobs.batch import item_state
from dsgeorref.contexts.job_orchestration.domain.jobs.model import (
    ITEM_TRANSITIONS,
    JobError,
    Plan,
    UnitSpec,
    transition,
)

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()
STAGES = ("prepare", "match", "estimate")


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def batch(plans, images=("a", "b", "c"), stages=STAGES):
    """A plan of `images`, each with the given stages, registered in the stand-in authority."""
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(f"test.{stage}", f"plan://{plan_id}/{image}/{stage}", "standard", item=image)
        for image in images
        for stage in stages
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return plan_id


def item_rows(dsn, job_id):
    return sql(
        dsn,
        "SELECT key, state, failure_code, result_ref FROM jobs.items "
        "WHERE job_id = %s ORDER BY position",
        (job_id,),
    )


def unit_rows(dsn, job_id):
    return sql(
        dsn,
        "SELECT i.key, u.stage, u.state FROM jobs.work_units u "
        "JOIN jobs.items i ON i.id = u.item_id WHERE u.job_id = %s ORDER BY i.position, u.stage",
        (job_id,),
    )


def where(lease, dsn):
    """(image, stage) of the unit a lease holds."""
    return sql(
        dsn,
        "SELECT i.key, u.stage FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
        "WHERE u.id = %s",
        (lease.unit_id,),
    )[0]


def clean(dsn):
    report = Invariants(PostgresJobsUnitOfWork(dsn), max_attempts=3).run()
    assert report["ok"], {k: v for k, v in report["checks"].items() if v["violations"]}


# Domain -------------------------------------------------------------------------------------


def test_plan_names_every_item_or_none():
    keyed = UnitSpec("test.match", "plan://p/0", "standard", item="img-1")
    plain = UnitSpec("test.match", "plan://p/1", "standard")
    with pytest.raises(JobError):
        Plan(uuid.uuid4(), "1.0.0", (keyed, plain))
    flat = Plan(uuid.uuid4(), "1.0.0", (plain, plain))
    assert [name for name, _stages in flat.items()] == ["unit-0", "unit-1"]


@pytest.mark.parametrize("bad", ["", " padded", "/etc/passwd", "C:\\scan.tif", "x" * 257, "a\nb"])
def test_item_key_is_short_printable_and_never_a_host_path(bad):
    with pytest.raises(JobError):
        UnitSpec("test.match", "plan://p/0", "standard", item=bad)


def test_items_keep_plan_order_and_stage_order():
    plan_id = uuid.uuid4()
    units = [
        UnitSpec("test.prepare", "plan://p/b/0", "standard", item="b"),
        UnitSpec("test.prepare", "plan://p/a/0", "standard", item="a"),
        UnitSpec("test.match", "plan://p/b/1", "standard", item="b"),
    ]
    items = Plan(plan_id, "1.0.0", tuple(units)).items()
    assert [(name, [u.payload_ref for u in stages]) for name, stages in items] == [
        ("b", ["plan://p/b/0", "plan://p/b/1"]),
        ("a", ["plan://p/a/0"]),
    ]


def unit(state, attempts=0):
    return {"state": state, "attempts": attempts}


@pytest.mark.parametrize(
    ("stages", "expected"),
    (
        ([unit("pending"), unit("blocked")], "pending"),
        ([unit("running", 1), unit("blocked")], "running"),
        ([unit("pending", 1), unit("blocked")], "running"),  # retry backoff: started
        ([unit("succeeded", 1), unit("pending")], "running"),
        ([unit("succeeded", 1), unit("succeeded", 1)], "succeeded"),
        ([unit("succeeded", 1), unit("failed", 1), unit("blocked")], "failed"),
        ([unit("quarantined", 1), unit("blocked")], "failed"),
        ([unit("succeeded", 1), unit("cancelled"), unit("cancelled")], "cancelled"),
    ),
)
def test_item_state_is_derived_from_its_stages(stages, expected):
    assert item_state(stages) == expected


def test_a_failed_item_runs_again_only_by_resume():
    assert transition(ITEM_TRANSITIONS, "failed", "running") == "running"
    for terminal in ("succeeded", "cancelled"):
        with pytest.raises(JobError):
            transition(ITEM_TRANSITIONS, terminal, "running")


# Service and engine on PostgreSQL -----------------------------------------------------------


def test_creation_offers_only_the_first_stage_of_each_item(service):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("batch"), batch(plans), "direct")
    assert item_rows(dsn, job["id"]) == [(k, "pending", None, None) for k in "abc"]
    states = [(image, stage, state) for image, stage, state in unit_rows(dsn, job["id"])]
    assert states == [
        (image, stage, "pending" if stage == 0 else "blocked")
        for image in "abc"
        for stage in (0, 1, 2)
    ]
    (created,) = sql(
        dsn, "SELECT payload FROM jobs.job_events WHERE job_id = %s AND sequence = 1", (job["id"],)
    )
    assert created[0]["items"] == 3 and created[0]["units"] == 9


def test_req_sch_002_a_stage_runs_only_after_the_stage_before_it(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("chain"), batch(plans), "direct")
    first = [engine.acquire() for _ in range(3)]
    assert sorted(where(lease, dsn) for lease in first) == [("a", 0), ("b", 0), ("c", 0)]
    assert engine.acquire() is None  # every other stage is blocked
    a0 = next(lease for lease in first if where(lease, dsn) == ("a", 0))
    engine.succeed(a0)
    a1 = engine.acquire()
    assert where(a1, dsn) == ("a", 1)
    assert item_rows(dsn, job["id"])[0][1] == "running"
    clean(dsn)


def run_all(engine, dsn, fail=None):
    """Drain the runnable stages; `fail` maps (image, stage) to a failure class."""
    while (lease := engine.acquire()) is not None:
        spot = where(lease, dsn)
        if fail and spot in fail:
            engine.fail(lease, fail[spot], f"{spot[0]}_bad")
        else:
            engine.succeed(lease, f"artifacts://{spot[0]}/{spot[1]}")


def test_req_bex_003_one_failed_image_never_stops_the_others(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("partial"), batch(plans), "direct")
    run_all(engine, dsn, fail={("b", 1): "permanent"})
    assert jobs.get(job["id"])["state"] == "partial"
    assert float(jobs.get(job["id"])["progress"]) == 1.0
    assert item_rows(dsn, job["id"]) == [
        ("a", "succeeded", None, "artifacts://a/2"),
        ("b", "failed", "b_bad", None),
        ("c", "succeeded", None, "artifacts://c/2"),
    ]
    # The stage after the failure never ran: it stays blocked, not cancelled.
    assert [s for image, _stage, s in unit_rows(dsn, job["id"]) if image == "b"] == [
        "succeeded",
        "failed",
        "blocked",
    ]
    clean(dsn)


def test_resume_continues_the_failed_image_from_its_failed_stage(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("resume"), batch(plans), "direct")
    run_all(engine, dsn, fail={("b", 1): "permanent"})
    jobs.resume(ACTOR, job["id"], key("resume"))
    assert item_rows(dsn, job["id"])[1][:2] == ("b", "running")
    resumed = []
    while (lease := engine.acquire()) is not None:
        resumed.append(where(lease, dsn))
        engine.succeed(lease, f"artifacts://again/{resumed[-1][1]}")
    # Stage 0 of b is not run again: only the failed stage and the one after it.
    assert resumed == [("b", 1), ("b", 2)]
    assert jobs.get(job["id"])["state"] == "succeeded"
    assert item_rows(dsn, job["id"])[1] == ("b", "succeeded", None, "artifacts://again/2")
    clean(dsn)


def test_a_quarantined_stage_fails_its_image_for_good(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("poison"), batch(plans, images=("a", "b")), "direct")
    run_all(engine, dsn, fail={("a", 0): "poison"})
    assert item_rows(dsn, job["id"])[0][:3] == ("a", "failed", "a_bad")
    assert jobs.get(job["id"])["state"] == "partial"
    # Nothing failed is resumable: the quarantined stage does not run again.
    with pytest.raises(JobError) as error:
        jobs.resume(ACTOR, job["id"], key("poison"))
    assert error.value.code == "transition_not_allowed"
    clean(dsn)


def test_cancel_ends_waiting_stages_now_and_running_ones_at_their_safe_point(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("cancel"), batch(plans, images=("a", "b")), "direct")
    a0, b0 = engine.acquire(), engine.acquire()
    engine.succeed(a0 if where(a0, dsn) == ("a", 0) else b0, "artifacts://a/0")
    running = b0 if where(a0, dsn) == ("a", 0) else a0
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    # a: stage 1 was pending, stage 2 blocked; both cancelled with the request.
    assert [s for image, _stage, s in unit_rows(dsn, job["id"]) if image == "a"] == [
        "succeeded",
        "cancelled",
        "cancelled",
    ]
    assert item_rows(dsn, job["id"])[0][:2] == ("a", "cancelled")
    assert jobs.get(job["id"])["state"] == "cancelling"
    engine.heartbeat(running)
    engine.stop(running)
    assert item_rows(dsn, job["id"]) == [
        ("a", "cancelled", None, None),
        ("b", "cancelled", None, None),
    ]
    assert jobs.get(job["id"])["state"] == "cancelled"
    clean(dsn)


def test_every_item_move_is_one_event_in_order(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("events"), batch(plans, images=("a",)), "direct")
    run_all(engine, dsn)
    moves = sql(
        dsn,
        "SELECT payload ->> 'from', payload ->> 'to' FROM jobs.job_events "
        "WHERE job_id = %s AND type = 'ItemStateChanged' ORDER BY sequence",
        (job["id"],),
    )
    assert moves == [("pending", "running"), ("running", "succeeded")]
    clean(dsn)


# Schema guards ------------------------------------------------------------------------------


def test_database_refuses_an_illegal_item_move(service):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("guard"), batch(plans, images=("a",)), "direct")
    with pytest.raises(psycopg.errors.CheckViolation, match="item transition"):
        sql(
            dsn,
            "UPDATE jobs.items SET state = 'succeeded', revision = revision + 1 WHERE job_id = %s",
            (job["id"],),
        )
    with pytest.raises(psycopg.errors.CheckViolation, match="stays in its item"):
        sql(
            dsn,
            "UPDATE jobs.work_units SET stage = 7, revision = revision + 1 "
            "WHERE job_id = %s AND stage = 2",
            (job["id"],),
        )


def test_downgrade_is_refused_while_a_batch_has_chained_stages(service):
    from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate

    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("keep"), batch(plans, images=("a",)), "direct")
    with pytest.raises(Exception, match="batch items exist"):
        migrate(dsn.replace("postgresql://", "postgresql+psycopg://", 1), "downgrade")
    assert sql(dsn, "SELECT version_num FROM jobs.alembic_version") == [("jobs_v10",)]


def ready_envelopes(dsn, job_id):
    rows = sql(
        dsn,
        "SELECT payload FROM jobs.outbox WHERE kind = 'TaskReady' AND aggregate_id = %s "
        "ORDER BY created_at, id",
        (job_id,),
    )
    return [row[0] for row in rows]


def test_worker_mode_offers_the_next_stage_only_when_the_one_before_succeeds(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("worker"), batch(plans, images=("a", "b")), "worker")
    offered = ready_envelopes(dsn, job["id"])
    assert len(offered) == 2  # the first stage of each image, nothing blocked
    lease = engine.claim(offered[0])
    assert where(lease, dsn) == ("a", 0)
    engine.succeed(lease, "artifacts://a/0")
    after = ready_envelopes(dsn, job["id"])
    assert len(after) == 3
    assert after[-1]["work_unit_id"] == str(
        sql(
            dsn,
            "SELECT u.id FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
            "WHERE i.job_id = %s AND i.key = 'a' AND u.stage = 1",
            (job["id"],),
        )[0][0]
    )
    clean(dsn)
