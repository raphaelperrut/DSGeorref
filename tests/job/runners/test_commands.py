"""STORY-0078 (#190): process commands for worker, direct runner, supervisor and readiness."""

import json
import uuid
from importlib import import_module

import psycopg
from celery import Celery
from dsgeorref.contexts.job_orchestration.adapters.messaging import commands

ACTOR, PROJECT = uuid.uuid4(), uuid.uuid4()


def env(dsn, **extra):
    return {"DSGEOREF_JOBS_DSN": dsn, "DSGEOREF_BROKER_URL": "memory://", **extra}


def no_drain(dsn):
    with psycopg.connect(dsn) as connection:
        connection.execute("TRUNCATE identity.drains, identity.outbox CASCADE")


def test_ready_exits_zero_only_when_admitting(jobs_db, capsys, monkeypatch):
    no_drain(jobs_db)
    assert commands.main(["ready"], env(jobs_db)) == 0
    assert json.loads(capsys.readouterr().out) == {
        "admission": True,
        "database": True,
        "ready": True,
    }

    class Draining:
        def active(self):
            return {"operationId": str(uuid.uuid4()), "state": "draining", "deadline": "x"}

    monkeypatch.setattr(commands, "drain_reports", lambda dsn: Draining())
    assert commands.main(["ready"], env(jobs_db)) == 1
    assert json.loads(capsys.readouterr().out)["admission"] is False


def test_unknown_command_prints_usage(jobs_db, capsys):
    no_drain(jobs_db)
    assert commands.main(["nope"], env(jobs_db)) == 2
    assert "supervise" in capsys.readouterr().err


def test_worker_command_registers_the_task_and_starts_prefork(jobs_db, monkeypatch):
    no_drain(jobs_db)
    started = {}

    def worker_main(app, argv):
        started["argv"], started["tasks"] = argv, set(app.tasks)

    monkeypatch.setattr(Celery, "worker_main", worker_main)
    queues = "dsgeorref.batch,dsgeorref.interactive"
    assert commands.main(["worker"], env(jobs_db, DSGEOREF_JOBS_QUEUES=queues)) == 0
    assert started["argv"] == ["worker", "--pool=prefork", "-Q", queues, "--loglevel=INFO"]
    assert "dsgeorref.jobs.run_unit" in started["tasks"]


class Once:
    """A Stop that ends the loop after the given number of checks."""

    def __init__(self, checks):
        self.checks = checks

    @property
    def requested(self):
        self.checks -= 1
        return self.checks < 0


def test_supervise_survives_a_failing_step(capsys):
    calls = []

    def broken():
        calls.append("broken")
        raise OSError("broker down")

    commands.supervise({"ok": (0, lambda: calls.append("ok")), "broken": (0, broken)}, Once(2))
    assert calls == ["ok", "broken", "ok", "broken"]
    assert "supervise broken failed: OSError" in capsys.readouterr().err


def test_direct_loop_runs_units_until_stopped(service):
    jobs, plans, dsn = service
    no_drain(dsn)
    job = jobs.create(ACTOR, PROJECT, f"loop-{uuid.uuid4().hex}", plans.add(PROJECT, 2), "direct")
    runtime = import_module("dsgeorref.contexts.job_orchestration.adapters.jobs.runtime")
    worker = runtime.build_worker(
        dsn, "loop", {"classic.match": lambda e, c: None}, commands.drain_reports(dsn)
    )
    commands.direct(worker, Once(3), idle_seconds=0)
    assert jobs.get(job["id"])["state"] == "succeeded"
