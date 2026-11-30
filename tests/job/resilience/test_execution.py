"""STORY-0084 (#196): the handler API on the runner and containment in the supervisor.

A handler returns its result reference and may save and restore checkpoints through
its `Context`; both go through the lease, so a contained or lost attempt commits
nothing. The supervisor loop runs `Engine.contain` at the contract interval.
"""

import hashlib
import time

import psycopg
import pytest
from conftest import ACTOR, PROJECT, key, ready_now, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.messaging import commands
from dsgeorref.contexts.job_orchestration.adapters.messaging.topology import Topology
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner, TaskFailure
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy


def manifest(code="1.0.0"):
    """A checkpoint manifest (EPIC-066); only the code version varies in these tests."""
    return {"format": "unit-state/1", "codeVersion": code, "inputs": {}, "schemas": {}}


def content(ref):
    """The content digest of a fake checkpoint: its content is the ref text itself."""
    return hashlib.sha256(ref.encode()).hexdigest()


V1, V2 = manifest("1.0.0"), manifest("2.0.0")


def unit(dsn):
    return sql(dsn, "SELECT state, failure_code, result_ref FROM jobs.work_units")[0]


def one_unit(service, label):
    jobs, plans, _dsn = service
    return jobs.create(ACTOR, PROJECT, key(label), plans.add(PROJECT, units=1), "direct")


def test_epic_016_execucao_result_is_published_by_the_success(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "result")
    Runner(engine, {"classic.match": lambda envelope, context: "artifacts://unit/out"}).run_once()
    assert unit(dsn) == ("succeeded", None, "artifacts://unit/out")


def test_epic_016_execucao_checkpoint_survives_a_crash(service, engine):
    _jobs, _plans, dsn = service
    one_unit(service, "resume")
    seen = []

    def handler(envelope, context):
        seen.append((context.restore(V1), context.restore(V2)))
        if len(seen) == 1:
            context.save(V1, "checkpoints://unit/step-1", content("checkpoints://unit/step-1"))
            raise RuntimeError("worker crashed after the checkpoint")
        context()
        return "artifacts://unit/out"

    runner = Runner(engine, {"classic.match": handler}, verifier=content)
    runner.run_once()
    assert unit(dsn) == ("pending", None, None)  # transient: retried by policy
    ready_now(dsn)
    runner.run_once()
    # The retry resumes from the checkpoint of the same compatibility, and only that one.
    assert seen == [(None, None), ("checkpoints://unit/step-1", None)]
    assert unit(dsn) == ("succeeded", None, "artifacts://unit/out")


@pytest.mark.parametrize(
    ("handler", "code"),
    (
        (lambda e, c: "/var/lib/dsgeorref/out.tif", "invalid_result"),
        (lambda e, c: 7, "invalid_result"),
        (
            lambda e, c: c.save({"codeVersion": "1"}, "checkpoints://x", "a" * 64),
            "invalid_checkpoint",
        ),
        (lambda e, c: c.save(V1, "/abs/path", "a" * 64), "invalid_checkpoint"),
        (lambda e, c: c.save(V1, "checkpoints://x", "A" * 64), "invalid_checkpoint"),
        (lambda e, c: c.restore("a" * 64), "invalid_checkpoint"),
    ),
)
def test_epic_016_execucao_untrusted_handler_values_fail_permanently(
    service, engine, handler, code
):
    _jobs, _plans, dsn = service
    one_unit(service, "untrusted")
    Runner(engine, {"classic.match": handler}).run_once()
    assert unit(dsn) == ("failed", code, None)  # never retried, nothing published
    assert sql(dsn, "SELECT count(*) FROM jobs.checkpoints") == [(0,)]


def test_epic_016_execucao_cancel_at_a_safe_point_keeps_nothing_partial(service, engine):
    jobs, _plans, dsn = service
    job = one_unit(service, "safe-point")

    def handler(envelope, context):
        context.save(V1, "checkpoints://unit/half", content("checkpoints://unit/half"))
        jobs.request_cancel(ACTOR, job["id"], key("cancel"))
        context()  # raises Cancelled
        return "artifacts://never"

    Runner(engine, {"classic.match": handler}).run_once()
    assert unit(dsn) == ("cancelled", None, None)
    assert jobs.get(job["id"])["state"] == "cancelled"


@pytest.mark.parametrize(
    "ending",
    (
        lambda: "artifacts://late",
        lambda: (_ for _ in ()).throw(TaskFailure("permanent", "bad_input")),
        lambda: (_ for _ in ()).throw(RuntimeError("crash")),
    ),
)
def test_epic_016_execucao_contained_attempt_commits_nothing(service, ending):
    jobs, _plans, dsn = service
    engine = Engine(PostgresJobsUnitOfWork(dsn), "worker", RetryPolicy(), 60, cancel_timeout=1)
    job = one_unit(service, "contained")

    def stuck(envelope, context):
        # Never reaches a safe point; the supervisor contains it meanwhile.
        jobs.request_cancel(ACTOR, job["id"], key("cancel"))
        time.sleep(1.2)
        assert engine.contain() == 1
        return ending()

    Runner(engine, {"classic.match": stuck}).run_once()  # the late effect is discarded
    assert unit(dsn) == ("cancelled", None, None)
    assert sql(dsn, "SELECT state, failure_code FROM jobs.attempts") == [
        ("cancelled", "cancel_timeout")
    ]


def test_contract_sets_the_containment_interval():
    topology = Topology.load()
    assert topology.intervals["contain"] == 5
    assert set(topology.intervals) == {"dispatch", "recover", "contain", "drain"}


def test_supervise_runs_containment(jobs_db, monkeypatch):
    with psycopg.connect(jobs_db) as connection:
        connection.execute("TRUNCATE identity.drains, identity.outbox CASCADE")
    captured = {}
    monkeypatch.setattr(commands, "supervise", lambda steps, stop: captured.update(steps))
    env = {"DSGEOREF_JOBS_DSN": jobs_db, "DSGEOREF_BROKER_URL": "memory://"}
    assert commands.main(["supervise"], env) == 0
    interval, step = captured["contain"]
    assert interval == 5
    assert step.__func__ is Engine.contain and step.__self__.cancel_timeout == 60
    assert list(captured) == ["dispatch", "recover", "contain", "drain", "capacity"]
    # EPIC-019: supervise records the hardware snapshot the Resource Governor reads.
    refresh, preflight = captured["capacity"]
    assert refresh == 60 and preflight.__func__.__name__ == "run"


def test_supervise_loop_contains_an_ignored_cancellation(service):
    jobs, _plans, dsn = service
    engine = Engine(PostgresJobsUnitOfWork(dsn), "worker", RetryPolicy(), 60, cancel_timeout=1)
    job = one_unit(service, "loop")
    engine.acquire()  # a unit that will never reach a safe point
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    time.sleep(1.2)

    class Once:
        checks = 1

        @property
        def requested(self):
            self.checks -= 1
            return self.checks < 0

    commands.supervise({"contain": (0, engine.contain)}, Once())
    assert unit(dsn) == ("cancelled", None, None)
    assert jobs.get(job["id"])["state"] == "cancelled"
