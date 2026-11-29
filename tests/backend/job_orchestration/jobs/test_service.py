"""STORY-0721/0722: job lifecycle, idempotency, cancel and resume on PostgreSQL (REQ-EPIC-014)."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.application.jobs.service import (
    Jobs,
    event_document,
)
from dsgeorref.contexts.job_orchestration.application.jobs.views import job_view
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from jsonschema import Draft202012Validator

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
EVENT = json.loads((ROOT / "contracts/events/job-event.schema.json").read_text("utf-8"))
ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def key(label):
    return f"{label}-{uuid.uuid4().hex}"


def fails(code, call, *args):
    with pytest.raises(JobError) as error:
        call(*args)
    assert error.value.code == code, error.value.code


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        return connection.execute(query, values).fetchall()


def run_all(engine, job):
    while (lease := engine.acquire()) is not None:
        job = engine.succeed(lease)
    return job


def test_job_event_sequence_and_outbox(service, engine):
    jobs, plans, dsn = service
    plan = plans.add(PROJECT, units=2)
    job = jobs.create(ACTOR, PROJECT, key("create"), plan, "direct")
    assert (job["state"], job["revision"], float(job["progress"])) == ("queued", 1, 0.0)
    assert [u["state"] for u in jobs.units(job["id"])] == ["pending", "pending"]
    job = run_all(engine, job)
    assert (job["state"], float(job["progress"])) == ("succeeded", 1.0)
    events = jobs.events(job["id"], 0, 200)
    assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
    assert events[0]["type"] == "JobCreated" and events[-1]["payload"]["to"] == "succeeded"
    # REQ-DBSCHEMA-009: every event has its outbox row, valid job-event 1.0.0.
    outbox = sql(
        dsn,
        "SELECT payload FROM jobs.outbox WHERE aggregate_id = %s ORDER BY created_at, id",
        (job["id"],),
    )
    assert len(outbox) == len(events)
    for (document,) in outbox:
        Draft202012Validator(EVENT).validate(document)
    assert event_document(events[0])["event_type"] == "JobCreated"
    view = job_view(job)
    assert set(view) == {
        "jobId",
        "projectId",
        "planId",
        "state",
        "progress",
        "revision",
        "createdAt",
        "updatedAt",
        "paused",  # OpenAPI 2.8.0 (EPIC-018)
        "priority",  # OpenAPI 2.11.0 (EPIC-068)
    }


def test_create_is_idempotent_and_fails_closed(service, jobs_db):
    jobs, plans, dsn = service
    plan = plans.add(PROJECT)
    same = key("same")
    first = jobs.create(ACTOR, PROJECT, same, plan)
    assert jobs.create(ACTOR, PROJECT, same, plan)["id"] == first["id"]
    fails("duplicate", jobs.create, ACTOR, PROJECT, same, plans.add(PROJECT))
    assert sql(dsn, "SELECT count(*) FROM jobs.jobs") == [(1,)]
    fails("plan_not_found", jobs.create, ACTOR, PROJECT, key("unknown"), uuid.uuid4())
    fails("plan_not_found", jobs.create, ACTOR, uuid.uuid4(), key("other-project"), plan)
    fails("invalid_input", jobs.create, ACTOR, PROJECT, "short", plan)
    fails("invalid_input", jobs.create, ACTOR, PROJECT, key("mode"), plan, "celery")
    # Until EPIC-029 composes the plan authority, nothing can be created.
    unwired = Jobs(PostgresJobsUnitOfWork(jobs_db))
    fails("plan_authority_unavailable", unwired.create, ACTOR, PROJECT, key("unwired"), plan)


def test_partial_failure_and_resume(service, engine):
    jobs, plans, _dsn = service
    job = jobs.create(ACTOR, PROJECT, key("partial"), plans.add(PROJECT, units=2), "direct")
    engine.succeed(engine.acquire())
    job = engine.fail(engine.acquire(), "permanent", "bad_input")
    assert (job["state"], float(job["progress"])) == ("partial", 1.0)
    fails("transition_not_allowed", jobs.request_cancel, ACTOR, job["id"], key("late-cancel"))
    resume = key("resume")
    job = jobs.resume(ACTOR, job["id"], resume)
    assert (job["state"], float(job["progress"])) == ("queued", 0.5)
    assert jobs.resume(ACTOR, job["id"], resume)["id"] == job["id"]
    job = engine.succeed(engine.acquire())
    assert job["state"] == "succeeded"
    assert [u["attempts"] for u in jobs.units(job["id"])] == [1, 2]
    fails("transition_not_allowed", jobs.resume, ACTOR, job["id"], key("resume-done"))


def test_cancel_paths(service, engine):
    jobs, plans, _dsn = service
    queued = jobs.create(ACTOR, PROJECT, key("q"), plans.add(PROJECT, units=3), "direct")
    cancelled = jobs.request_cancel(ACTOR, queued["id"], key("cancel-q"))
    assert cancelled["state"] == "cancelled" and cancelled["cancel_requested"] is True
    assert {u["state"] for u in jobs.units(queued["id"])} == {"cancelled"}
    assert engine.acquire() is None

    running = jobs.create(ACTOR, PROJECT, key("r"), plans.add(PROJECT, units=2), "direct")
    lease = engine.acquire()
    cancel = key("cancel-r")
    assert jobs.request_cancel(ACTOR, running["id"], cancel)["state"] == "cancelling"
    assert jobs.request_cancel(ACTOR, running["id"], cancel)["id"] == running["id"]
    # The running unit sees the request at its next safe point and stops there.
    assert engine.heartbeat(lease) is True
    assert engine.stop(lease)["state"] == "cancelled"
    assert [u["state"] for u in jobs.units(running["id"])] == ["cancelled", "cancelled"]

    mixed = jobs.create(ACTOR, PROJECT, key("m"), plans.add(PROJECT, units=2), "direct")
    engine.succeed(engine.acquire())
    lease = engine.acquire()
    jobs.request_cancel(ACTOR, mixed["id"], key("cancel-m"))
    assert engine.stop(lease)["state"] == "partial"


def test_quarantine_and_queries(service, engine):
    jobs, plans, _dsn = service
    job = jobs.create(ACTOR, PROJECT, key("bad"), plans.add(PROJECT, units=1), "direct")
    fails("job_not_found", jobs.get, uuid.uuid4())
    fails("invalid_input", jobs.events, job["id"], -1, 10)
    fails("invalid_input", jobs.events, job["id"], 0, 201)
    lease = engine.acquire()
    # Stopping without a cancellation request is not a safe-point stop.
    fails("transition_not_allowed", engine.stop, lease)
    job = engine.fail(lease, "poison", "undecodable")
    assert job["state"] == "failed"
    assert jobs.units(job["id"])[0]["state"] == "quarantined"
    # Quarantined work is not resumable: there is nothing failed to retry.
    fails("transition_not_allowed", jobs.resume, ACTOR, job["id"], key("poison"))


def test_concurrent_creates_with_one_key_make_one_job(service):
    jobs, plans, dsn = service
    plan, same = plans.add(PROJECT), key("race")
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = set(pool.map(lambda _: jobs.create(ACTOR, PROJECT, same, plan)["id"], range(8)))
    assert len(ids) == 1
    assert sql(dsn, "SELECT count(*) FROM jobs.jobs") == [(1,)]
    assert sql(dsn, "SELECT count(*) FROM jobs.work_units") == [(2,)]
