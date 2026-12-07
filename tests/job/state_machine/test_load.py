"""STORY-0073 (#185): load with concurrent workers, clean and with injected failures."""

import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError
from test_fault_injection import invariants, sql

# Load tests: the nightly run and a manual dispatch run them, not every pull request.
pytestmark = pytest.mark.scale

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()
JOBS, UNITS, WORKERS = 200, 5, 8


def make_jobs(service):
    jobs, plans, _dsn = service
    return [
        jobs.create(ACTOR, PROJECT, f"load-{uuid.uuid4().hex}", plans.add(PROJECT, UNITS), "direct")
        for _ in range(JOBS)
    ]


def drain(dsn, act):
    executed, lock = [], threading.Lock()

    def worker(name):
        engine = build_engine(dsn, name)
        idle = 0
        while idle < 3:
            lease = engine.acquire()
            if lease is None:
                idle += 1
                # Units in retry backoff become runnable again in this test immediately.
                with psycopg.connect(dsn) as connection:
                    connection.execute(
                        "UPDATE jobs.work_units SET not_before = now(), revision = revision + 1 "
                        "WHERE state = 'pending' AND not_before > now()"
                    )
                continue
            idle = 0
            with lock:
                executed.append(lease.unit_id)
            try:
                act(engine, lease)
            except JobError as error:
                assert error.code == "lease_lost"

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(worker, [f"w{i}" for i in range(WORKERS)]))
    return executed, time.monotonic() - started


def test_load_clean(service):
    _jobs, _plans, dsn = service
    make_jobs(service)
    executed, elapsed = drain(dsn, lambda engine, lease: engine.succeed(lease))
    assert len(executed) == len(set(executed)) == JOBS * UNITS
    assert sql(dsn, "SELECT state, count(*) FROM jobs.jobs GROUP BY state") == [("succeeded", JOBS)]
    invariants(dsn)
    print(f"\nload clean: {JOBS * UNITS} units, {WORKERS} workers, {elapsed:.1f}s")
    assert elapsed < 120


def test_load_with_transient_failures(service):
    _jobs, _plans, dsn = service
    make_jobs(service)
    rng, lock = random.Random(14), threading.Lock()

    def flaky(engine, lease):
        with lock:
            unlucky = rng.random() < 0.3
        if unlucky:
            engine.fail(lease, "transient", "handler_crashed")
        else:
            engine.succeed(lease)

    executed, elapsed = drain(dsn, flaky)
    open_units = sql(
        dsn, "SELECT count(*) FROM jobs.work_units WHERE state IN ('pending', 'running')"
    )
    assert open_units == [(0,)]
    # Every unit ran at most max_attempts times; failures only after the third try.
    assert sql(dsn, "SELECT max(attempts) FROM jobs.work_units") <= [(3,)]
    assert sql(
        dsn, "SELECT count(*) FROM jobs.work_units WHERE state = 'failed' AND attempts < 3"
    ) == [(0,)]
    states = dict(sql(dsn, "SELECT state, count(*) FROM jobs.jobs GROUP BY state"))
    assert sum(states.values()) == JOBS and set(states) <= {"succeeded", "partial", "failed"}
    invariants(dsn)
    print(f"\nload flaky: {len(executed)} attempts, {elapsed:.1f}s, jobs {states}")
