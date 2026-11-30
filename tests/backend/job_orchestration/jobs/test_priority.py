"""EPIC-068 Lote 2 (#232): the job priority an administrator sets (REQ-BEX-004).

A priority multiplies the aging of the job's stages and orders the queue; it never relaxes
a budget, the interactive reserve, a circuit breaker or a share. Every change is audited
as JobPriorityChanged, and a resume of failed work starts again at normal.
"""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from conftest import GIB, seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_governor,
    resource_document,
    resource_profile,
    snapshot_source,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.domain.jobs.fairness import (
    Candidate,
    Contention,
    Waiting,
    protected,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import (
    Capacity,
    Demand,
    ResourceProfile,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec

ADMIN, PROJECT = uuid.uuid4(), uuid.uuid4()
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
PROFILE = resource_profile()
STANDARD = PROFILE.classes["standard"]


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def key():
    return f"priority-{uuid.uuid4().hex}"


def create(service, images=("a",), project=PROJECT):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec("test.ok", f"plan://{plan_id}/{image}", "standard", item=image) for image in images
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ADMIN, project, key(), plan_id, "direct")


def rejected(code, call, *args):
    with pytest.raises(JobError) as error:
        call(*args)
    assert error.value.code == code


# Rules --------------------------------------------------------------------------------------


def test_the_profile_declares_the_priority_factors():
    assert dict(PROFILE.fairness.priorities) == {"low": 0.25, "normal": 1.0, "high": 4.0}
    since = NOW - timedelta(seconds=10)
    ages = {p: PROFILE.fairness.age("standard", since, NOW, p) for p in ("low", "normal", "high")}
    assert ages == {"low": 5.0, "normal": 20.0, "high": 80.0}  # 10 s x weight 2 x factor


@pytest.mark.parametrize(
    "factors",
    [
        {"low": 0.25, "normal": 2, "high": 4},
        {"low": 2, "normal": 1, "high": 4},
        {"low": 0.25, "normal": 1, "high": 0.5},
        {"low": 0, "normal": 1, "high": 4},
        {"low": 0.25, "normal": 1, "high": True},
        {"low": 0.25, "normal": 1},
    ],
)
def test_untrusted_priority_factors_are_refused(factors):
    document = resource_document()
    document["fairness"]["priority_factors"] = factors
    with pytest.raises(JobError):
        ResourceProfile.load(document)


def test_a_high_priority_stage_is_protected_from_starvation_sooner():
    machine = Capacity(NOW, Demand(64 * GIB, 3200, 100 * GIB, 0))
    newcomer = Candidate(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "standard", None)

    def waiting(priority):
        # 40 s waiting x weight 2 = 80 < aging_seconds 120; x high factor 4 = 320.
        stage = Waiting(
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
            "standard",
            STANDARD,
            NOW - timedelta(seconds=40),
            "cpu",
            priority,
        )
        view = Contention(Demand(), Demand(), Demand(), (stage,))
        return protected(PROFILE, machine.budget, view, newcomer, NOW)

    assert waiting("normal") is None
    assert waiting("high") is not None


# On PostgreSQL ------------------------------------------------------------------------------


def test_an_administrator_changes_the_priority_and_it_is_audited(service):
    jobs, _plans, dsn = service
    job = create(service)
    assert jobs.get(job["id"])["priority"] == "normal"
    jobs.set_priority(ADMIN, job["id"], "high", key())
    assert jobs.get(job["id"])["priority"] == "high"
    ((payload,),) = sql(
        dsn,
        "SELECT payload FROM jobs.job_events WHERE job_id = %s AND type = 'JobPriorityChanged'",
        (job["id"],),
    )
    assert payload == {"from": "normal", "to": "high", "actor": str(ADMIN)}


def test_priority_rules(service, engine):
    jobs, _plans, _dsn = service
    job = create(service)
    rejected("invalid_input", jobs.set_priority, ADMIN, job["id"], "urgent", key())
    rejected("transition_not_allowed", jobs.set_priority, ADMIN, job["id"], "normal", key())
    rejected("job_not_found", jobs.set_priority, ADMIN, uuid.uuid4(), "high", key())
    jobs.request_cancel(ADMIN, job["id"], key())
    rejected("transition_not_allowed", jobs.set_priority, ADMIN, job["id"], "high", key())
    done = create(service)
    engine.succeed(engine.acquire(), "artifacts://out")
    assert jobs.get(done["id"])["state"] == "succeeded"
    rejected("transition_not_allowed", jobs.set_priority, ADMIN, done["id"], "high", key())


def test_a_repeated_request_replays_and_another_payload_conflicts(service):
    jobs, _plans, dsn = service
    job, same = create(service), key()
    jobs.set_priority(ADMIN, job["id"], "high", same)
    jobs.set_priority(ADMIN, job["id"], "high", same)
    events = sql(
        dsn,
        "SELECT count(*) FROM jobs.job_events WHERE job_id = %s AND type = 'JobPriorityChanged'",
        (job["id"],),
    )
    assert events == [(1,)]
    rejected("duplicate", jobs.set_priority, ADMIN, job["id"], "low", same)


def test_the_queue_serves_the_higher_priority_first(service, engine):
    jobs, _plans, _dsn = service
    older = create(service, ["o"])
    newer = create(service, ["n"])
    lower = create(service, ["l"])
    jobs.set_priority(ADMIN, newer["id"], "high", key())
    jobs.set_priority(ADMIN, lower["id"], "low", key())
    order = [engine.acquire().job_id for _ in range(3)]
    assert order == [newer["id"], older["id"], lower["id"]]


def test_a_priority_never_relaxes_the_budget(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn, cores=2)  # 1360 millicores for non-interactive work: one stage at a time
    engine = build_engine(dsn, "priority-budget")
    first = create(service, ["a"])
    urgent = create(service, ["u"])
    jobs.set_priority(ADMIN, urgent["id"], "high", key())
    running = engine.acquire()
    assert running.job_id == urgent["id"]
    assert engine.acquire() is None  # high priority, still within the budget
    assert first is not None


def test_a_resume_of_failed_work_starts_again_at_normal(service, engine):
    jobs, _plans, _dsn = service
    job = create(service)
    jobs.set_priority(ADMIN, job["id"], "high", key())
    engine.fail(engine.acquire(), "permanent", "bad_input")
    assert jobs.get(job["id"])["state"] == "failed"
    assert jobs.get(job["id"])["priority"] == "high"  # the record of the run that ended
    jobs.resume(ADMIN, job["id"], key())
    assert jobs.get(job["id"])["priority"] == "normal"


def test_the_governor_shows_the_queue_by_effective_aging(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn, cores=2)
    engine = build_engine(dsn, "priority-queue")
    create(service, ["busy"])
    normal = create(service, ["n"])
    high = create(service, ["h"])
    assert engine.acquire() is not None  # the oldest job takes the machine
    jobs.set_priority(ADMIN, high["id"], "high", key())
    assert engine.acquire() is None  # both others now wait
    sql(
        dsn,
        "UPDATE jobs.work_units SET waiting_since = now() - interval '30 seconds', "
        "revision = revision + 1 WHERE state = 'pending'",
    )
    governor = build_governor(dsn)
    with PostgresJobsUnitOfWork(dsn)() as store:
        queue = governor.state(store)["queue"]
    assert [stage["jobId"] for stage in queue] == [str(high["id"]), str(normal["id"])]
    assert queue[0]["priority"] == "high" and queue[1]["priority"] == "normal"
    assert queue[0]["effectiveAging"] == pytest.approx(4 * queue[1]["effectiveAging"], rel=0.05)


def test_a_returned_reservation_wakes_the_higher_priority_first(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn, cores=2)  # one standard stage at a time
    document = resource_document()
    document["admission"]["wake_on_release"] = 1  # one stage woken: the order decides which
    governor = Governor(ResourceProfile.load(document), snapshot_source(dsn), cache_seconds=0)
    engine = build_engine(dsn, "priority-wake", governor=governor)
    busy = create(service, ["busy"])
    create(service, ["older"])
    newer = create(service, ["newer"])
    first = engine.acquire()
    assert first.job_id == busy["id"] and engine.acquire() is None  # the others wait
    jobs.set_priority(ADMIN, newer["id"], "high", key())
    engine.succeed(first, "artifacts://busy")
    assert engine.acquire().job_id == newer["id"]  # woken first, though it came last
