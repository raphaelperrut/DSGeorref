"""EPIC-069 Lote 4 (#233): the scheduler's SLOs per class (REQ-SMO-003, Owner decision 4).

Evaluated when read, from PostgreSQL. A violation is counted per class (per kind label for a
breaker) with its worst duration, never per id; it ends as soon as its cause does.
"""

import json
import re
import time
import uuid

import psycopg
import pytest
from conftest import seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.observing import build_slos, slo_profile
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.slos import SchedulerSlos
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec
from dsgeorref.contexts.job_orchestration.domain.jobs.slos import SloProfile

ACTOR = uuid.uuid4()
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
LONG = {"interactive": 3600, "standard": 3600, "batch": 3600, "gpu": 3600}


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def key():
    return f"slo-{uuid.uuid4().hex}"


def create(service, images, resource_class="standard", kind="test.ok"):
    jobs, plans, _dsn = service
    plan_id, project = uuid.uuid4(), uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", resource_class, item=image) for image in images
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, project, key(), plan_id, "direct")


def expire(dsn, unit_ids, seconds=1):
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - make_interval(secs => %s), "
        "revision = revision + 1 WHERE id = ANY(%s)",
        (seconds, list(unit_ids)),
    )


def found(read):
    return {
        (v["signal"], v["resourceClass"], v["kind"]): (v["count"], v["worstSeconds"])
        for v in read["violations"]
    }


def test_class_slos_wait_starvation_stalled_jobs_gpu_lease_and_breaker_recovery_alerts(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn, cores=2)  # one standard stage at a time under the governor
    governed, plain = build_engine(dsn, "slo"), Engine(PostgresJobsUnitOfWork(dsn), "slo-plain")
    profile = SloProfile(
        wait_seconds={**LONG, "standard": 10},
        starvation_seconds={**dict.fromkeys(LONG, 7200), "standard": 20},
        stalled_job_seconds=1,
        stuck_lease_seconds=5,
        breaker_seconds=1,
    )
    slos = SchedulerSlos(PostgresJobsUnitOfWork(dsn), resource_profile(), profile, "other")
    assert slos.read()["state"] == "ok"
    # Wait and starvation: one stage runs, two wait; one past both limits, one past the first.
    waiting = create(service, ["w0", "w1", "w2"])
    assert governed.acquire() is not None and governed.acquire() is None
    for image, seconds in (("w1", 30), ("w2", 15)):
        sql(
            dsn,
            "UPDATE jobs.work_units u SET waiting_since = now() - make_interval(secs => %s), "
            "revision = u.revision + 1 FROM jobs.items i "
            "WHERE i.id = u.item_id AND i.key = %s AND u.job_id = %s",
            (seconds, image, waiting["id"]),
        )
    # A breaker: three lost leases of one kind open its circuit; the job then has nothing running.
    flaky = create(service, ["f0", "f1", "f2", "f3"], "batch", "test.flaky")
    lost = [plain.acquire(classes=("batch",)) for _ in range(3)]
    expire(dsn, [lease.unit_id for lease in lost])
    # One lost lease of another kind: its circuit stays closed, so it is no breaker.
    once = create(service, ["o"], "interactive", "test.once")
    expire(dsn, [plain.acquire(classes=("interactive",)).unit_id])
    assert plain.recover()["expired"] == 4
    # A job that ran a stage and was then paused: it is not stalled, it was asked to wait.
    paused = create(service, ["p0", "p1"], "batch", "test.ok")
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now() + interval '1 hour', "
        "revision = revision + 1 WHERE job_id = %s AND state = 'pending'",
        (flaky["id"],),
    )
    plain.succeed(plain.acquire(classes=("batch",)), "artifacts://p0")
    jobs.pause(ACTOR, paused["id"], key())
    # Two GPU stages with expired leases: one long ago, one just now (under the limit).
    gpu = create(service, ["g0", "g1"], "gpu")
    old, new = plain.acquire(classes=("gpu",)), plain.acquire(classes=("gpu",))
    expire(dsn, [old.unit_id], seconds=30)
    expire(dsn, [new.unit_id], seconds=0)
    time.sleep(1.2)  # past the stalled-job and breaker limits of one second

    read = slos.read()
    assert read["state"] == "violated"
    assert UUID.findall(json.dumps(read)) == []  # counted per class or kind label, never per id
    violations = found(read)
    assert set(violations) == {
        ("wait", "standard", None),
        ("starvation", "standard", None),
        ("stalled_job", None, None),
        ("stuck_lease", "gpu", None),
        ("breaker", None, "other"),
    }
    assert violations[("wait", "standard", None)][0] == 2
    assert violations[("starvation", "standard", None)][0] == 1
    assert violations[("wait", "standard", None)][1] >= 30
    # The flaky and the once jobs have nothing running; the paused one does not count.
    assert violations[("stalled_job", None, None)][0] == 2
    assert violations[("stuck_lease", "gpu", None)][0] == 1
    assert violations[("stuck_lease", "gpu", None)][1] >= 30
    (breakers, since) = violations[("breaker", None, "other")]
    assert breakers == 1 and since >= 1  # test.once lost a lease, but its circuit is closed
    assert read["objectives"]["waitSeconds"]["standard"] == 10
    # The same state under a longer breaker limit: the streak is too short to violate it.
    patient = SloProfile(profile.wait_seconds, profile.starvation_seconds, 3600, 5, 3600)
    calm = SchedulerSlos(PostgresJobsUnitOfWork(dsn), resource_profile(), patient, "other")
    assert {v["signal"] for v in calm.read()["violations"]} == {"wait", "starvation", "stuck_lease"}

    # Recovery: each violation ends as soon as its cause does.
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now(), revision = revision + 1 "
        "WHERE job_id = %s AND state = 'pending'",
        (flaky["id"],),
    )
    probe = plain.acquire(classes=("batch",))
    assert probe.job_id == flaky["id"]
    plain.succeed(probe, "artifacts://probe")  # the kind ran once: its breaker recovered
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now(), revision = revision + 1 "
        "WHERE job_id = %s AND state = 'pending'",
        (once["id"],),
    )
    plain.succeed(plain.acquire(classes=("interactive",)), "artifacts://once")  # it ends
    jobs.pause(ACTOR, waiting["id"], key())  # a paused job does not wait
    assert plain.recover()["expired"] == 2  # both GPU leases are closed
    healed = slos.read()
    assert (healed["state"], healed["violations"]) == ("ok", [])
    assert gpu is not None


@pytest.mark.parametrize(
    "change",
    [
        {"wait_seconds": {"standard": 10}},
        {"starvation_seconds": {**LONG, "standard": 3600}},  # not above the wait limit
        {"stalled_job_seconds": 0},
        {"stuck_lease_seconds": True},
        {"breaker_seconds": 7 * 86400 + 1},
    ],
)
def test_an_untrusted_slo_profile_is_refused(change):
    document = {
        "slos": {
            "wait_seconds": dict(LONG),
            "starvation_seconds": dict.fromkeys(LONG, 7200),
            "stalled_job_seconds": 1800,
            "stuck_lease_seconds": 120,
            "breaker_seconds": 600,
        }
    }
    SloProfile.load(document)  # the base is valid
    document["slos"].update(change)
    with pytest.raises(JobError):
        SloProfile.load(document)


def test_the_repository_profile_declares_the_slos(service):
    profile = slo_profile()
    assert profile.wait_seconds == {"batch": 3600, "gpu": 1800, "interactive": 30, "standard": 900}
    assert all(profile.starvation_seconds[c] > profile.wait_seconds[c] for c in LONG)
    _jobs, _plans, dsn = service
    shown = build_slos(dsn).read()
    assert shown["state"] == "ok" and shown["objectives"]["breakerSeconds"] == 600
