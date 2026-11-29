"""EPIC-067 Lote 3 (#231): pause and resume one image of a batch (REQ-BEX-007).

A paused item starts nothing new; its running stage finishes, and the rest of the batch
goes on. Resuming offers its pending stages again. Closing or cancelling it ends the
pause, and the database refuses a pause anywhere else.
"""

import uuid

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.invariants import Invariants
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label="k"):
    return f"{label}-{uuid.uuid4().hex}"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def batch(plans, images=("a", "b"), stages=2):
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(f"test.s{stage}", f"plan://{plan_id}/{image}/{stage}", "standard", item=image)
        for image in images
        for stage in range(stages)
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return plan_id


def item_id(dsn, job, image):
    return sql(dsn, "SELECT id FROM jobs.items WHERE job_id = %s AND key = %s", (job["id"], image))[
        0
    ][0]


def where(dsn, lease):
    return sql(
        dsn,
        "SELECT i.key, u.stage FROM jobs.work_units u JOIN jobs.items i ON i.id = u.item_id "
        "WHERE u.id = %s",
        (lease.unit_id,),
    )[0]


def drain(engine, dsn):
    ran = []
    while (lease := engine.acquire()) is not None:
        ran.append(where(dsn, lease))
        engine.succeed(lease, f"artifacts://{ran[-1][0]}/{ran[-1][1]}")
    return ran


def events(dsn, job, *types):
    rows = sql(
        dsn,
        "SELECT type, payload FROM jobs.job_events WHERE job_id = %s AND type = ANY(%s) "
        "ORDER BY sequence",
        (job["id"], list(types)),
    )
    return [(kind, payload["key"]) for kind, payload in rows]


def ready(dsn, job):
    rows = sql(
        dsn,
        "SELECT payload FROM jobs.outbox WHERE kind = 'TaskReady' AND aggregate_id = %s "
        "ORDER BY created_at, id",
        (job["id"],),
    )
    return [row[0] for row in rows]


def clean(dsn):
    report = Invariants(PostgresJobsUnitOfWork(dsn), max_attempts=3).run()
    assert report["ok"], {k: v for k, v in report["checks"].items() if v["violations"]}


def rejected(code, call, *args):
    with pytest.raises(JobError) as error:
        call(*args)
    assert error.value.code == code


def test_a_paused_image_finishes_its_stage_and_starts_nothing_more(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans), "direct")
    first = engine.acquire()
    assert where(dsn, first) == ("a", 0)
    jobs.pause_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    engine.succeed(first, "artifacts://a/0")  # the running stage finishes
    assert drain(engine, dsn) == [("b", 0), ("b", 1)]  # the rest of the batch goes on
    assert jobs.get(job["id"])["state"] == "running"
    jobs.resume_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    assert drain(engine, dsn) == [("a", 1)]
    assert jobs.get(job["id"])["state"] == "succeeded"
    assert events(dsn, job, "ItemPaused", "ItemResumed") == [
        ("ItemPaused", "a"),
        ("ItemResumed", "a"),
    ]
    clean(dsn)


def test_worker_mode_offers_nothing_for_a_paused_image_until_it_resumes(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans), "worker")
    a0, b0 = ready(dsn, job)
    jobs.pause_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    assert engine.claim(a0) is None  # a delivery for the paused image starts nothing
    lease = engine.claim(b0)
    engine.succeed(lease, "artifacts://b/0")
    assert len(ready(dsn, job)) == 3  # b's next stage only
    jobs.resume_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    offered = ready(dsn, job)
    assert len(offered) == 4 and offered[-1]["work_unit_id"] == a0["work_unit_id"]
    assert engine.claim(offered[-1]) is not None
    clean(dsn)


def test_the_next_stage_of_a_paused_image_is_not_offered(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans, images=("a",)), "worker")
    (a0,) = ready(dsn, job)
    lease = engine.claim(a0)
    jobs.pause_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    engine.succeed(lease, "artifacts://a/0")
    assert len(ready(dsn, job)) == 1  # stage 1 became pending, but no TaskReady
    jobs.resume_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    assert len(ready(dsn, job)) == 2


def test_lifting_the_job_pause_does_not_lift_an_image_pause(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans), "direct")
    jobs.pause_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    jobs.pause(ACTOR, job["id"], key())
    jobs.resume(ACTOR, job["id"], key())  # the job pause only
    assert drain(engine, dsn) == [("b", 0), ("b", 1)]
    items = {row["key"]: row for row in jobs.items(job["id"], 0, 10)[0]}
    assert items["a"]["paused_at"] is not None and items["b"]["paused_at"] is None


def test_pause_and_resume_rules(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans), "direct")
    a, b = item_id(dsn, job, "a"), item_id(dsn, job, "b")
    rejected("transition_not_allowed", jobs.resume_item, ACTOR, job["id"], a, key())
    jobs.pause_item(ACTOR, job["id"], a, key())
    rejected("transition_not_allowed", jobs.pause_item, ACTOR, job["id"], a, key())
    rejected("item_not_found", jobs.pause_item, ACTOR, job["id"], uuid.uuid4(), key())
    # Cancelling a paused image ends its pause; a cancelled image is never paused again.
    jobs.cancel_item(ACTOR, job["id"], a, key())
    assert sql(dsn, "SELECT paused_at FROM jobs.items WHERE id = %s", (a,)) == [(None,)]
    rejected("transition_not_allowed", jobs.pause_item, ACTOR, job["id"], a, key())
    drain(engine, dsn)
    assert jobs.get(job["id"])["state"] in {"succeeded", "partial", "cancelled"}
    rejected("transition_not_allowed", jobs.pause_item, ACTOR, job["id"], b, key())
    clean(dsn)


def test_a_repeated_request_replays_its_outcome(service):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans), "direct")
    a, same = item_id(dsn, job, "a"), key()
    first = jobs.pause_item(ACTOR, job["id"], a, same)
    assert jobs.pause_item(ACTOR, job["id"], a, same)["id"] == first["id"]
    assert len(events(dsn, job, "ItemPaused")) == 1
    with pytest.raises(JobError):  # the same key for another image conflicts
        jobs.pause_item(ACTOR, job["id"], item_id(dsn, job, "b"), same)


def test_closing_an_image_ends_its_pause(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans, images=("a",), stages=1), "direct")
    lease = engine.acquire()
    jobs.pause_item(ACTOR, job["id"], item_id(dsn, job, "a"), key())
    engine.succeed(lease, "artifacts://a/0")  # its last stage: the image closes
    assert sql(dsn, "SELECT state, paused_at FROM jobs.items") == [("succeeded", None)]
    assert jobs.get(job["id"])["state"] == "succeeded"


def test_the_database_refuses_a_pause_on_a_closed_image(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key(), batch(plans, images=("a",), stages=1), "direct")
    drain(engine, dsn)
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(
            dsn,
            "UPDATE jobs.items SET paused_at = now(), revision = revision + 1, updated_at = now()",
        )


def test_the_invariant_catches_a_stage_started_after_the_pause(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key(), batch(plans, images=("a",)), "direct")
    lease = engine.acquire()
    # Forge history: the image was paused before its running stage started.
    sql(
        dsn,
        "UPDATE jobs.items SET paused_at = now() - interval '1 hour', revision = revision + 1",
    )
    report = Invariants(PostgresJobsUnitOfWork(dsn), max_attempts=3).run()
    assert report["checks"]["item_pause"]["violations"]
    assert lease is not None and job is not None
