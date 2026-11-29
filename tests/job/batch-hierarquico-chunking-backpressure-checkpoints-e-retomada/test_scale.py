"""EPIC-018 Lote 3: the 40/100/300 scale ladder over real Celery workers (REQ-SCL-001, BEX-010).

Each rung runs a batch of N images x 3 stages through RabbitMQ with the batch profile of
the repository (window 8). While it runs the test samples, every supervision tick, how
many images and stages are open and the resident memory of the worker processes. It
asserts that the fan-out never exceeds the window, that memory does not grow with N,
that every image succeeds with each stage after the one before it, and that reconcile
passes. Fault injection kills the worker in the middle of a batch.

Runs only where a broker exists (CI sets FOUNDATION_BROKER_URL).
"""

import importlib.util
import json
import os
import time
import uuid
from pathlib import Path

import pytest
from conftest import ACTOR, PROJECT, ROOT, key, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import batch_profile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import Plan, UnitSpec

BROKER = os.environ.get("FOUNDATION_BROKER_URL")
pytestmark = pytest.mark.skipif(not BROKER, reason="needs RabbitMQ (FOUNDATION_BROKER_URL)")
STAGES = 3
WORKER_CONCURRENCY = 4

spec = importlib.util.spec_from_file_location(
    "epic016_resilience",
    ROOT / "tests/job/retries-redelivery-cancelamento-retomada-e-idempotencia/test_resilience.py",
)
resilience = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resilience)
broker, workers, supervisor = resilience.broker, resilience.workers, resilience.supervisor
wait_for, reconciled, TERMINAL = resilience.wait_for, resilience.reconciled, resilience.TERMINAL
WINDOW = batch_profile().items_in_flight


def create(service, images):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec("test.ok", f"plan://{plan_id}/{image}/{stage}", "standard", item=image)
        for image in images
        for stage in range(STAGES)
    )
    plans.known[(PROJECT, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, PROJECT, key("scale"), plan_id, "worker")["id"]


def rss_kib(pgid):
    """Resident memory of every process in a process group (the worker and its pool)."""
    total = 0
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
            if int(fields[2]) != pgid:  # field 5 of stat: process group
                continue
            for line in (stat.parent / "status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1])
        except (OSError, IndexError, ValueError):
            continue  # the process ended while it was read
    return total


def open_now(dsn, job_id):
    return sql(
        dsn,
        "SELECT (SELECT count(*) FROM jobs.items WHERE job_id = %s AND admitted_at IS NOT NULL "
        "AND state IN ('pending', 'running')), "
        "(SELECT count(*) FROM jobs.work_units WHERE job_id = %s "
        "AND state IN ('pending', 'running'))",
        (job_id, job_id),
    )[0]


def run_batch(service, supervisor, workers, images, on_tick=None, seconds=600):
    """Run one batch to its end and return what was observed while it ran."""
    _jobs, _plans, dsn = service
    job_id = create(service, images)
    started = time.monotonic()
    peaks = {"items_open": 0, "units_open": 0, "worker_rss_kib": 0}

    def done():
        supervisor.tick()
        items_open, units_open = open_now(dsn, job_id)
        peaks["items_open"] = max(peaks["items_open"], items_open)
        peaks["units_open"] = max(peaks["units_open"], units_open)
        for process in workers.processes.values():
            peaks["worker_rss_kib"] = max(peaks["worker_rss_kib"], rss_kib(process.pid))
        if on_tick is not None:
            on_tick(job_id)
        (state,) = sql(dsn, "SELECT state FROM jobs.jobs WHERE id = %s", (job_id,))[0]
        return state in TERMINAL

    wait_for(done, seconds, f"a batch of {len(images)} images")
    return job_id, peaks | {"seconds": round(time.monotonic() - started, 1)}


def check_batch(dsn, job_id, images):
    assert sql(dsn, "SELECT state FROM jobs.jobs WHERE id = %s", (job_id,)) == [("succeeded",)]
    states = sql(
        dsn, "SELECT state, count(*) FROM jobs.items WHERE job_id = %s GROUP BY 1", (job_id,)
    )
    assert states == [("succeeded", images)]
    # Every stage started only after the stage before it of the same image succeeded.
    out_of_order = sql(
        dsn,
        "SELECT count(*) FROM jobs.work_units u JOIN jobs.work_units p "
        "ON p.item_id = u.item_id AND p.stage = u.stage - 1 "
        "JOIN jobs.attempts a ON a.work_unit_id = u.id "
        "JOIN jobs.attempts pa ON pa.work_unit_id = p.id AND pa.state = 'succeeded' "
        "WHERE u.job_id = %s AND a.started_at < pa.finished_at",
        (job_id,),
    )
    assert out_of_order == [(0,)]
    reconciled(dsn)


def test_epic_018_escala_ladder_keeps_fan_out_and_memory_bounded(
    service, supervisor, workers, record_property
):
    _jobs, _plans, dsn = service
    workers.start("w1", concurrency=WORKER_CONCURRENCY)
    report = {"window": WINDOW, "stages": STAGES, "worker_concurrency": WORKER_CONCURRENCY}
    for size in (40, 100, 300):
        images = [f"img-{n:03}" for n in range(size)]
        job_id, observed = run_batch(service, supervisor, workers, images)
        check_batch(dsn, job_id, size)
        # The broker never sees more than the window: one open stage per admitted image.
        assert observed["items_open"] <= WINDOW
        assert observed["units_open"] <= WINDOW
        report[str(size)] = observed
    print(json.dumps(report))  # visible with -s; also kept as a junit property
    record_property("scale_ladder", json.dumps(report))
    # Memory does not grow with the batch: 300 images cost what 40 cost, within noise.
    base, top = report["40"]["worker_rss_kib"], report["300"]["worker_rss_kib"]
    assert top <= base * 1.25 + 32 * 1024, report


def test_epic_018_escala_worker_killed_mid_batch_finishes_without_redoing_stages(
    service, supervisor, workers
):
    _jobs, _plans, dsn = service
    workers.start("doomed", concurrency=WORKER_CONCURRENCY)
    images = [f"img-{n:03}" for n in range(40)]
    killed = {}

    def strike(job_id):
        if killed:
            return
        (done,) = sql(
            dsn,
            "SELECT count(*) FROM jobs.items WHERE job_id = %s AND state = 'succeeded'",
            (job_id,),
        )[0]
        if done >= 10:
            killed["at"] = done
            workers.kill("doomed")  # SIGKILL to the whole pool, stages in flight
            workers.start("survivor", concurrency=WORKER_CONCURRENCY)

    job_id, _observed = run_batch(service, supervisor, workers, images, on_tick=strike)
    assert killed, "the worker was never killed"
    check_batch(dsn, job_id, len(images))
    # Only the stages in flight at the kill ran twice; finished stages never ran again.
    twice = sql(
        dsn,
        "SELECT count(*) FROM jobs.work_units WHERE job_id = %s AND attempts > 1",
        (job_id,),
    )[0][0]
    assert twice <= WORKER_CONCURRENCY
    finished_again = sql(
        dsn,
        "SELECT count(*) FROM jobs.attempts a JOIN jobs.attempts b "
        "ON b.work_unit_id = a.work_unit_id AND b.number > a.number "
        "WHERE a.job_id = %s AND a.state = 'succeeded'",
        (job_id,),
    )
    assert finished_again == [(0,)]


def test_epic_018_escala_pause_and_cancel_one_image_with_real_workers(service, supervisor, workers):
    jobs, _plans, dsn = service
    workers.start("w1", concurrency=WORKER_CONCURRENCY)
    images = [f"img-{n:03}" for n in range(40)]
    actions = {}

    def control(job_id):
        (done,) = sql(
            dsn,
            "SELECT count(*) FROM jobs.items WHERE job_id = %s AND state = 'succeeded'",
            (job_id,),
        )[0]
        if "paused" not in actions and done >= 5:
            jobs.pause(ACTOR, job_id, key("pause"))
            actions["paused"] = time.monotonic()
            target = sql(
                dsn,
                "SELECT id FROM jobs.items WHERE job_id = %s AND key = 'img-039'",
                (job_id,),
            )[0][0]
            jobs.cancel_item(ACTOR, job_id, target, key("cancel"))
        elif "paused" in actions and "resumed" not in actions:
            if time.monotonic() - actions["paused"] < 3:
                return
            # While paused, nothing new started: no stage of a waiting image ran.
            (running,) = sql(
                dsn,
                "SELECT count(*) FROM jobs.work_units WHERE job_id = %s AND state = 'running'",
                (job_id,),
            )[0]
            actions["running_after_pause"] = running
            jobs.resume(ACTOR, job_id, key("resume"))
            actions["resumed"] = True

    job_id, observed = run_batch(service, supervisor, workers, images, on_tick=control)
    assert actions.get("resumed") and actions["running_after_pause"] == 0
    assert observed["items_open"] <= WINDOW
    states = dict(sql(dsn, "SELECT key, state FROM jobs.items WHERE job_id = %s", (job_id,)))
    assert states.pop("img-039") == "cancelled"
    assert set(states.values()) == {"succeeded"}
    assert sql(dsn, "SELECT state, paused FROM jobs.jobs WHERE id = %s", (job_id,)) == [
        ("partial", False)
    ]
    reconciled(dsn)
