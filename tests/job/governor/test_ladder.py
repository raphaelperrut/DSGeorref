"""EPIC-019 Lote 3: concurrent batches on a tight budget (REQ-RES-001, REQ-SCL-001, SCH-003).

A machine of 4 cores leaves 3200 millicores after headroom and 2720 to non-interactive
stages: two standard stages at a time. Six direct runners, each with its own engine, race
for three batches of two projects. Each rung of the ladder runs the batches to their end
and then rebuilds, from the attempts the database recorded, the exact timeline of what
ran: at no instant did the reservations pass the budget, every stage succeeded once,
the project that came second was not starved (it started long before the first ended)
and reconcile passes.
"""

import json
import threading
import time
import uuid

import pytest
from conftest import ACTOR, fixtures, key, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_invariants,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec

FIRST, SECOND = uuid.uuid4(), uuid.uuid4()
RUNNERS, STAGES, STAGE_SECONDS = 6, 2, 0.05
TERMINAL = {"succeeded", "failed", "partial", "cancelled"}
NON_INTERACTIVE_CPU = int(4 * 1000 * 0.8 * (1 - 0.15))  # 2720


def batch(service, project, images):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec("test.slow", f"plan://{plan_id}/{image}/{stage}", "standard", item=image)
        for image in images
        for stage in range(STAGES)
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, project, key("ladder"), plan_id, "direct")["id"]


def slow(envelope, context):
    time.sleep(STAGE_SECONDS)
    context()
    return f"artifacts://{envelope['work_unit_id']}"


def run(dsn, job_ids, seconds=240):
    """Six runners until every batch ends; the budget is checked afterwards, exactly."""
    stop, errors = threading.Event(), []

    def loop(name):
        runner = Runner(build_engine(dsn, name), {"test.slow": slow})
        try:
            while not stop.is_set():
                if not runner.run_once():
                    time.sleep(0.02)
        except Exception as error:  # surfaced by the test, never swallowed
            errors.append(repr(error))
            stop.set()

    threads = [threading.Thread(target=loop, args=(f"ladder-{n}",)) for n in range(RUNNERS)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline and not stop.is_set():
            states = sql(dsn, "SELECT state FROM jobs.jobs WHERE id = ANY(%s)", (job_ids,))
            if {state for (state,) in states} <= TERMINAL:
                break
            time.sleep(0.1)
    finally:
        stop.set()
        for thread in threads:
            thread.join()
    assert not errors, errors
    return time.monotonic() - (deadline - seconds)


def peak_reserved(dsn):
    """The largest sum of reserved millicores at any attempt start (the timeline is exact:
    reservations only grow when an attempt starts)."""
    rows = sql(
        dsn,
        "SELECT max(load) FROM (SELECT (SELECT COALESCE(sum(b.reserved_cpu_millicores), 0) "
        "FROM jobs.attempts b WHERE b.started_at <= a.started_at "
        "AND (b.finished_at IS NULL OR b.finished_at > a.started_at)) AS load "
        "FROM jobs.attempts a) loads",
    )
    return int(rows[0][0] or 0)


def peak_running(dsn):
    rows = sql(
        dsn,
        "SELECT max(n) FROM (SELECT (SELECT count(*) FROM jobs.attempts b "
        "WHERE b.started_at <= a.started_at "
        "AND (b.finished_at IS NULL OR b.finished_at > a.started_at)) AS n "
        "FROM jobs.attempts a) counts",
    )
    return int(rows[0][0] or 0)


@pytest.mark.scale
def test_epic_019_escala_concurrent_batches_never_pass_the_budget(service, record_property):
    _jobs, _plans, dsn = service
    fixtures.seed_capacity(dsn, cores=4)
    standard = resource_profile().classes["standard"].cpu_millicores
    report = {"runners": RUNNERS, "budget_millicores": NON_INTERACTIVE_CPU}
    for size in (8, 32, 96):
        sql(
            dsn,
            "TRUNCATE jobs.requests, jobs.outbox, jobs.job_events, jobs.scheduler_decisions, "
            "jobs.checkpoint_decisions, jobs.checkpoint_releases, jobs.checkpoints, "
            "jobs.items, jobs.attempts, jobs.work_units, jobs.jobs",
        )
        images = [f"img-{n:03}" for n in range(size)]
        first = [batch(service, FIRST, images), batch(service, FIRST, images)]
        second = batch(service, SECOND, images)
        seconds = run(dsn, [*first, second])
        states = sql(dsn, "SELECT state, count(*) FROM jobs.jobs GROUP BY 1")
        assert states == [("succeeded", 3)], states
        # Every stage ran exactly once: nothing was lost or redone under contention.
        attempts = sql(dsn, "SELECT state, count(*) FROM jobs.attempts GROUP BY 1")
        assert attempts == [("succeeded", 3 * size * STAGES)], attempts
        # REQ-RES-001: at no instant did the reservations pass the budget.
        assert peak_reserved(dsn) <= NON_INTERACTIVE_CPU
        assert peak_running(dsn) == NON_INTERACTIVE_CPU // standard  # and it was used
        # REQ-SCH-003: the second project started long before the first project ended.
        (started,) = sql(
            dsn, "SELECT min(started_at) FROM jobs.attempts WHERE job_id = %s", (second,)
        )[0]
        (ended,) = sql(
            dsn, "SELECT max(finished_at) FROM jobs.attempts WHERE job_id = ANY(%s)", (first,)
        )[0]
        assert started < ended
        share = sql(
            dsn,
            "SELECT count(*) FILTER (WHERE job_id = %s)::float / count(*) FROM jobs.attempts "
            "WHERE started_at <= %s",
            (second, ended),
        )[0][0]
        report[str(size)] = {
            "seconds": round(seconds, 1),
            "peak_reserved": peak_reserved(dsn),
            "second_project_share_while_first_ran": round(share, 2),
        }
        # Reported, not asserted: measured ~0.33 with the shares and ~0.2 without them (the
        # wake order alone already avoids starvation). The shares themselves are proven
        # deterministically in tests/backend/job_orchestration/jobs/test_fairness.py.
        report_ok = build_invariants(dsn).run()
        assert report_ok["ok"], report_ok
    print(json.dumps(report))
    record_property("governor_ladder", json.dumps(report))
