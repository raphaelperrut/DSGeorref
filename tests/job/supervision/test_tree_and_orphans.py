"""EPIC-067 Lote 2 (#231): the stage's whole process tree, its memory, and orphans.

The child is a subreaper, so a grandchild that leaves the group stays in its tree and is
killed with it. The tree's resident memory is held to the governor's reservation. A
registry of live stages lets the next worker on the host reap what a dead one left.
Every stage the worker ends records StageKilled with the reason.
"""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import (
    ACTOR,
    PROJECT,
    expire,
    key,
    running,
    sql,
    stage_events,
    wait_entries,
    wait_pids,
)
from dsgeorref.contexts.job_orchestration.adapters.jobs import processes
from dsgeorref.contexts.job_orchestration.adapters.jobs.registry import Registry
from dsgeorref.contexts.job_orchestration.adapters.jobs.supervisor import ProcessSupervisor
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import SupervisionProfile

sys.path.insert(0, str(Path(__file__).parent))
import supervised_handlers as handlers

KIND = "classic.match"
HERE = Path(__file__).parent
ROOT = next(path for path in HERE.parents if (path / "pyproject.toml").is_file())


def profile(wall_clock=30, grace=1):
    return SupervisionProfile.load(
        {
            "heartbeat_seconds": 1,
            "memory_sample_seconds": 1,
            "process_defaults": {"wall_clock_seconds": wall_clock, "grace_seconds": grace},
            "kinds": {KIND: {"mode": "process"}},
        }
    )


@pytest.fixture
def registry(tmp_path):
    return Registry(tmp_path / "registry")


@pytest.fixture
def pidfile(tmp_path, monkeypatch):
    path = tmp_path / "pids"
    monkeypatch.setenv("SUPERVISION_PIDFILE", str(path))
    return path


def one_job(service, resource_class="standard"):
    jobs, plans, _dsn = service
    plan = plans.add(PROJECT, units=1, resource_class=resource_class)
    return jobs.create(ACTOR, PROJECT, key("tree"), plan, "direct")


def unit(dsn):
    return sql(dsn, "SELECT state, failure_code FROM jobs.work_units")[0]


def reasons(dsn):
    return [payload["reason"] for kind, payload in stage_events(dsn) if kind == "StageKilled"]


def run(engine, handler, registry, **limits):
    Runner(engine, {KIND: handler}, ProcessSupervisor(profile(**limits), registry)).run_once()


def in_background(engine, handler, registry, **limits):
    supervisor = ProcessSupervisor(profile(**limits), registry)
    thread = threading.Thread(target=Runner(engine, {KIND: handler}, supervisor).run_once)
    thread.start()
    return thread


def cancel(service, job):
    service[0].request_cancel(ACTOR, job["id"], key("cancel"))


def test_a_grandchild_that_left_the_group_dies_with_the_stage(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    run(engine, handlers.escapes_and_returns, registry)
    (escaped,) = wait_pids(pidfile)
    assert unit(dsn) == ("succeeded", None)
    assert not running(escaped)
    assert reasons(dsn) == []  # a stage that ended on its own was not killed


def test_a_double_forked_daemon_dies_with_the_stage(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    run(engine, handlers.daemonizes_and_returns, registry)
    (daemon,) = wait_pids(pidfile)
    assert unit(dsn) == ("succeeded", None)
    assert not running(daemon)


def test_cancellation_reaches_a_grandchild_that_left_the_group(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    job = one_job(service)
    thread = in_background(engine, handlers.escapes_and_hangs, registry)
    (escaped,) = wait_pids(pidfile)
    time.sleep(1.5)  # a memory sample sees the grandchild in the tree
    cancel(service, job)
    thread.join(20)
    assert not thread.is_alive()
    assert unit(dsn) == ("cancelled", None)
    assert not running(escaped)
    assert reasons(dsn) == ["cancel_requested"]


def test_a_tree_above_its_reservation_is_killed_permanently(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    one_job(service, "interactive")  # the profile reserves 256 MiB for this class
    started = time.monotonic()
    run(engine, handlers.hogs_memory, registry)
    (pid,) = wait_pids(pidfile)
    assert time.monotonic() - started < 20
    assert unit(dsn) == ("failed", "resource_exceeded")
    assert not running(pid)
    assert reasons(dsn) == ["resource_exceeded"]


def test_the_reasons_the_worker_ends_a_stage_are_recorded(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    run(engine, handlers.stuck, registry, wall_clock=2)
    assert reasons(dsn) == ["stage_timeout"]

    job = one_job(service)
    thread = in_background(engine, handlers.ignores_cancel, registry, grace=1)
    wait_pids(pidfile, count=2)
    cancel(service, job)
    thread.join(20)
    assert reasons(dsn) == ["stage_timeout", "cancel_grace_exceeded"]


def test_a_lost_lease_is_recorded_as_such(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    thread = in_background(engine, handlers.stuck, registry)
    (pid,) = wait_pids(pidfile)
    (unit_id,) = sql(dsn, "SELECT id FROM jobs.work_units")[0]
    expire(dsn, unit_id)
    thread.join(20)
    assert not running(pid)
    assert reasons(dsn) == ["lease_lost"]


def test_a_live_stage_is_registered_with_its_worker(service, engine, registry, pidfile):
    _jobs, _plans, _dsn = service
    job = one_job(service)
    thread = in_background(engine, handlers.cooperative, registry)
    (pid,) = wait_pids(pidfile)
    (entry,) = wait_entries(registry)
    assert entry.name.startswith(f"{pid}-") and entry.stat().st_mode & 0o777 == 0o600
    assert list(registry.orphans()) == []  # its worker (this process) is alive
    cancel(service, job)
    thread.join(20)
    assert list(registry.directory.glob("*.json")) == []


def test_the_next_worker_reaps_what_a_killed_worker_left(service, engine, registry, pidfile):
    _jobs, _plans, dsn = service
    one_job(service)
    worker = subprocess.Popen(
        [
            sys.executable,
            "-X",
            "utf8",
            str(HERE / "orphan_worker.py"),
            dsn,
            str(registry.directory),
        ],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src/backend")},
    )
    try:
        (stage,) = wait_pids(pidfile)
        while not list(registry.directory.glob("*.json")):
            time.sleep(0.05)
    finally:
        worker.send_signal(signal.SIGKILL)  # the worker dies; its stage does not
        worker.wait()
    assert running(stage)
    reaped = ProcessSupervisor(profile(), registry).reap(engine)
    assert reaped == 1 and not running(stage)
    ((kind, payload),) = stage_events(dsn)
    assert kind == "OrphanReaped" and payload["processes"] >= 1
    assert list(registry.directory.glob("*.json")) == []


def test_registry_must_be_private(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    shared.chmod(0o755)
    with pytest.raises(ValueError):
        Registry(shared)
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    (tmp_path / "link").symlink_to(target)
    with pytest.raises(ValueError):
        Registry(tmp_path / "link")


def test_an_unreadable_entry_is_dropped_never_trusted(registry):
    bogus = registry.directory / "1-1.json"
    bogus.write_text('{"worker": "nope"}')
    assert list(registry.orphans()) == [] and not bogus.exists()


def test_a_reused_pid_is_never_signalled():
    sleeper = subprocess.Popen(["sleep", "600"])
    try:
        pid, start = processes.identity(sleeper.pid)
        processes.signal_all({(pid, start + 1)}, signal.SIGKILL)  # another process's identity
        time.sleep(0.2)
        assert sleeper.poll() is None
        processes.signal_all({(pid, start)}, signal.SIGKILL)
        assert sleeper.wait(5) == -signal.SIGKILL
    finally:
        sleeper.kill()
