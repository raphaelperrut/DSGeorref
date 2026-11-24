"""STORY-0082/0083 (#194, #195): cooperative cancellation with containment (REQ-EPIC-018).

A unit that never reaches a safe point is fenced off after the timeout; results become
visible only with the success commit and units already done keep theirs.
"""

import time

import psycopg
import pytest
from conftest import ACTOR, PROJECT, key, rejected, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import CONTRACT
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy


def engine_with_timeout(dsn, seconds):
    return Engine(PostgresJobsUnitOfWork(dsn), "worker", RetryPolicy(), 60, cancel_timeout=seconds)


def test_contract_sets_the_containment_timeout():
    import json

    cancellation = json.loads(CONTRACT.read_text(encoding="utf-8"))["cancellation"]
    assert cancellation["containment_timeout_seconds"] == 60
    assert "cancel_timeout" in cancellation["containment"]


def test_cancel_records_when_it_was_requested(service, engine):
    jobs, plans, _dsn = service
    job = jobs.create(ACTOR, PROJECT, key("when"), plans.add(PROJECT, units=1), "direct")
    engine.acquire()
    cancelled = jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    assert cancelled["cancel_requested_at"] is not None
    assert cancelled["state"] == "cancelling"


def test_req_epic_018_containment_after_the_timeout(service):
    jobs, plans, dsn = service
    engine = engine_with_timeout(dsn, 1)
    job = jobs.create(ACTOR, PROJECT, key("contain"), plans.add(PROJECT, units=3), "direct")
    done = engine.acquire()
    engine.succeed(done, "artifacts://result/0")
    stuck = engine.acquire()  # never reaches a safe point
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    assert engine.contain() == 0  # still inside the cooperative window
    time.sleep(1.2)
    assert engine.contain() == 1
    assert engine.contain() == 0  # already contained
    units = sql(
        dsn,
        "SELECT position, state, result_ref FROM jobs.work_units WHERE job_id = %s "
        "ORDER BY position",
        (job["id"],),
    )
    assert units == [
        (0, "succeeded", "artifacts://result/0"),
        (1, "cancelled", None),
        (2, "cancelled", None),
    ]
    attempt = sql(
        dsn, "SELECT state, failure_code FROM jobs.attempts WHERE id = %s", (stuck.attempt_id,)
    )
    assert attempt == [("cancelled", "cancel_timeout")]
    assert jobs.get(job["id"])["state"] == "partial"  # the finished unit is preserved
    # The contained attempt can no longer commit anything.
    rejected("lease_lost", engine.succeed, stuck, "artifacts://late")
    rejected("lease_lost", engine.heartbeat, stuck)
    assert sql(
        dsn, "SELECT count(*) FROM jobs.work_units WHERE result_ref = 'artifacts://late'"
    ) == [(0,)]


def test_units_without_cancellation_are_never_contained(service):
    jobs, plans, dsn = service
    engine = engine_with_timeout(dsn, 1)
    jobs.create(ACTOR, PROJECT, key("busy"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    time.sleep(1.2)
    assert engine.contain() == 0
    engine.heartbeat(lease)


def test_cooperative_stop_before_the_timeout_publishes_nothing(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("coop"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    assert engine.heartbeat(lease) is True  # safe point sees the request
    engine.stop(lease)
    assert sql(dsn, "SELECT state, result_ref FROM jobs.work_units") == [("cancelled", None)]
    assert jobs.get(job["id"])["state"] == "cancelled"


@pytest.mark.parametrize(
    "ref",
    ("", "/var/lib/dsgeorref/out.tif", "C:\\out.tif", "file:///x", "~/x", "a\x00b", "x" * 1025, 7),
)
def test_untrusted_result_refs_are_rejected(service, engine, ref):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("ref"), plans.add(PROJECT, units=1), "direct")
    lease = engine.acquire()
    rejected("invalid_input", engine.succeed, lease, ref)
    assert sql(dsn, "SELECT state, result_ref FROM jobs.work_units") == [("running", None)]


def test_results_exist_only_on_success_and_never_change(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("result"), plans.add(PROJECT, units=2), "direct")
    engine.succeed(engine.acquire(), "artifacts://a")
    failed = engine.acquire()
    engine.fail(failed, "permanent", "bad_input")
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(
            dsn,
            "UPDATE jobs.work_units SET result_ref = 'artifacts://b', revision = revision + 1 "
            "WHERE state = 'failed'",
        )
    with pytest.raises(psycopg.errors.CheckViolation, match="published only by the success"):
        sql(
            dsn,
            "UPDATE jobs.work_units SET result_ref = 'artifacts://other', "
            "revision = revision + 1 WHERE state = 'succeeded'",
        )
    assert sql(dsn, "SELECT result_ref FROM jobs.work_units ORDER BY position") == [
        ("artifacts://a",),
        (None,),
    ]
