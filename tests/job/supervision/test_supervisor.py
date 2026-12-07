"""EPIC-067 Lote 1 (#231): a supervised stage runs in a child process of its own group.

The worker heartbeats for it and kills the whole group (SIGTERM, SIGKILL after the grace)
when the job is cancelled, the lease is lost or the wall clock runs out; nothing the
stage started outlives it. The Context works across the pipe, fenced by the lease.
"""

import os
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import ACTOR, PROJECT, expire, key, ready_now, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.registry import Registry
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_supervisor,
    supervision_profile,
)
from dsgeorref.contexts.job_orchestration.adapters.jobs.supervisor import ProcessSupervisor
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import SupervisionProfile

sys.path.insert(0, str(Path(__file__).parent))
import supervised_handlers as handlers

KIND = "classic.match"


REGISTRY = {}


def profile(wall_clock=30, grace=1, kind=KIND):
    return SupervisionProfile.load(
        {
            "heartbeat_seconds": 1,
            "memory_sample_seconds": 1,
            "process_defaults": {"wall_clock_seconds": wall_clock, "grace_seconds": grace},
            "kinds": {kind: {"mode": "process"}},
        }
    )


def supervisor(wall_clock=30, grace=1):
    return ProcessSupervisor(profile(wall_clock, grace), Registry(REGISTRY["path"]))


@pytest.fixture(autouse=True)
def registry(tmp_path):
    REGISTRY["path"] = tmp_path / "registry"
    yield REGISTRY["path"]
    # Every stage removes its entry when it ends.
    assert list(REGISTRY["path"].glob("*.json")) == []


@pytest.fixture
def pidfile(tmp_path, monkeypatch):
    path = tmp_path / "pids"
    monkeypatch.setenv("SUPERVISION_PIDFILE", str(path))  # the spawned child inherits it
    return path


def pids(path, count=1, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and len(lines := path.read_text().split()) >= count:
            return [int(line) for line in lines]
        time.sleep(0.05)
    raise AssertionError("the supervised handler never started")


def alive(pid):
    """A zombie is dead: in a container nobody may reap a reparented grandchild."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state not in ("Z", "X")


def one_job(service, label="supervised"):
    jobs, plans, _dsn = service
    return jobs.create(ACTOR, PROJECT, key(label), plans.add(PROJECT, units=1), "direct")


def unit(dsn):
    return sql(dsn, "SELECT state, failure_code, result_ref FROM jobs.work_units")[0]


def attempt_codes(dsn):
    return [row[0] for row in sql(dsn, "SELECT failure_code FROM jobs.attempts ORDER BY 1")]


def in_background(runner):
    thread = threading.Thread(target=runner.run_once)
    thread.start()
    return thread


def cancel(service, job):
    jobs, _plans, _dsn = service
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))


def test_result_comes_back_from_another_process(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: handlers.returns}, supervisor()).run_once()
    state, code, ref = unit(dsn)
    assert (state, code) == ("succeeded", None)
    # The placement crossed the pipe, and the handler did not run in the worker.
    assert ref.startswith("artifacts://unit/cpu/") and ref != f"artifacts://unit/cpu/{os.getpid()}"


def test_checkpoints_and_failure_classes_cross_the_pipe(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    runner = Runner(engine, {KIND: handlers.checkpoints}, supervisor(), handlers.content)
    runner.run_once()
    assert unit(dsn) == ("pending", None, None)  # transient: retried by policy
    assert attempt_codes(dsn) == ["handler_crashed"]
    ready_now(dsn)
    runner.run_once()
    assert unit(dsn) == ("succeeded", None, "artifacts://unit/resumed")


def test_a_bad_context_value_is_the_handlers_permanent_failure(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: handlers.bad_checkpoint}, supervisor()).run_once()
    assert unit(dsn)[:2] == ("failed", "invalid_checkpoint")


def test_cooperative_handler_stops_at_its_safe_point(service, engine, pidfile):
    _jobs, _plans, dsn = service
    job = one_job(service)
    thread = in_background(Runner(engine, {KIND: handlers.cooperative}, supervisor()))
    (pid,) = pids(pidfile)
    cancel(service, job)
    thread.join(20)
    assert not thread.is_alive()
    assert unit(dsn)[:2] == ("cancelled", None)
    assert not alive(pid)


def test_cancellation_kills_a_handler_that_never_reaches_a_safe_point(service, engine, pidfile):
    """Decision 4: the heartbeat sees the request and kills the group, no safe point needed."""
    _jobs, _plans, dsn = service
    job = one_job(service)
    thread = in_background(Runner(engine, {KIND: handlers.stuck}, supervisor()))
    (pid,) = pids(pidfile)
    started = time.monotonic()
    cancel(service, job)
    thread.join(20)
    assert not thread.is_alive() and time.monotonic() - started < 5
    assert unit(dsn)[:2] == ("cancelled", None)
    assert not alive(pid)


def test_sigterm_ignored_means_sigkill_after_the_grace(service, engine, pidfile):
    _jobs, _plans, dsn = service
    job = one_job(service)
    thread = in_background(Runner(engine, {KIND: handlers.stubborn}, supervisor(grace=2)))
    (pid,) = pids(pidfile)
    started = time.monotonic()
    cancel(service, job)
    thread.join(20)
    elapsed = time.monotonic() - started
    assert not thread.is_alive() and 2 <= elapsed < 8  # the grace was given, then SIGKILL
    assert unit(dsn)[:2] == ("cancelled", None)
    assert not alive(pid)


def test_a_handler_that_ignores_cancellation_is_killed_after_the_grace(service, engine, pidfile):
    _jobs, _plans, dsn = service
    job = one_job(service)
    thread = in_background(Runner(engine, {KIND: handlers.ignores_cancel}, supervisor(grace=2)))
    (pid,) = pids(pidfile)
    cancel(service, job)
    thread.join(20)
    assert not thread.is_alive()
    assert unit(dsn)[:2] == ("cancelled", None)
    assert not alive(pid)


def test_nothing_the_stage_started_outlives_it(service, engine, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: handlers.leaves_a_grandchild}, supervisor()).run_once()
    (grandchild,) = pids(pidfile)
    assert unit(dsn)[:2] == ("succeeded", None)
    assert not alive(grandchild)


def test_the_handler_gets_sigterm_before_sigkill(service, engine, pidfile):
    _jobs, _plans, dsn = service
    job = one_job(service)
    thread = in_background(Runner(engine, {KIND: handlers.cleans_up_on_sigterm}, supervisor()))
    pids(pidfile)
    cancel(service, job)
    thread.join(20)
    assert not thread.is_alive()
    assert pidfile.read_text().split()[-1] == "terminated"
    assert unit(dsn)[:2] == ("cancelled", None)


def test_a_grandchild_that_ignores_sigterm_is_killed_too(service, engine, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: handlers.grandchild_ignores_sigterm}, supervisor()).run_once()
    (grandchild,) = pids(pidfile)
    assert unit(dsn)[:2] == ("succeeded", None)
    assert not alive(grandchild)


def test_wall_clock_is_a_transient_stage_timeout(service, engine, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    started = time.monotonic()
    Runner(engine, {KIND: handlers.stuck}, supervisor(wall_clock=2)).run_once()
    (pid,) = pids(pidfile)
    assert time.monotonic() - started < 10
    assert unit(dsn)[:2] == ("pending", None)  # retried by policy
    assert attempt_codes(dsn) == ["stage_timeout"]
    assert not alive(pid)


def test_a_child_that_dies_without_an_outcome_is_a_crash(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: handlers.crashes}, supervisor()).run_once()
    assert unit(dsn)[:2] == ("pending", None)
    assert attempt_codes(dsn) == ["handler_crashed"]


def test_a_result_that_cannot_travel_is_a_permanent_failure(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: handlers.unpicklable}, supervisor()).run_once()
    assert unit(dsn)[:2] == ("failed", "invalid_result")


def test_a_handler_that_cannot_be_isolated_fails_permanently(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    Runner(engine, {KIND: lambda envelope, context: None}, supervisor()).run_once()
    assert unit(dsn)[:2] == ("failed", "handler_not_isolable")


def test_a_lost_lease_kills_the_group_and_commits_nothing(service, engine, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    thread = in_background(Runner(engine, {KIND: handlers.stuck}, supervisor()))
    (pid,) = pids(pidfile)
    (unit_id,) = sql(dsn, "SELECT id FROM jobs.work_units")[0]
    expire(dsn, unit_id)
    thread.join(20)
    assert not thread.is_alive()
    assert not alive(pid)
    assert unit(dsn) == ("running", None, None)  # recovery, not this attempt, decides


def test_unsupervised_kinds_still_run_in_the_worker(service, engine):
    _jobs, _plans, dsn = service
    one_job(service)
    unsupervised = ProcessSupervisor(profile(kind="other.kind"), Registry(REGISTRY["path"]))
    Runner(engine, {KIND: lambda e, c: f"artifacts://unit/{os.getpid()}"}, unsupervised).run_once()
    assert unit(dsn) == ("succeeded", None, f"artifacts://unit/{os.getpid()}")


def test_the_contract_supervises_nothing_until_a_kind_is_declared():
    contract = supervision_profile()
    assert contract.heartbeat_seconds == 5 and dict(contract.kinds) == {}
    assert not build_supervisor(60).supervises(KIND)
