"""The four canonical tests of EPIC-016 (#175), on the disposable PostgreSQL.

They read the epic end to end through the public services (Jobs, Engine, Runner,
Worker) and end with the `reconcile` checks passing.
"""

import json
import time

from conftest import ACTOR, PROJECT, expire, key, ready_now, rejected, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_dispatcher,
    build_invariants,
)
from dsgeorref.contexts.job_orchestration.application.jobs.engine import Engine
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.application.jobs.worker import Worker
from dsgeorref.contexts.job_orchestration.domain.jobs.model import RetryPolicy

COMPAT = {"format": "unit-state/1", "codeVersion": "1.0.0", "inputs": {}, "schemas": {}}
CONTENT = "c" * 64  # the content digest these checkpoints declare


def reconciled(dsn):
    report = build_invariants(dsn).run()
    assert report["ok"], report


def events(dsn, job_id):
    return sql(dsn, "SELECT count(*) FROM jobs.job_events WHERE job_id = %s", (job_id,))[0][0]


def unit_rows(dsn, job_id):
    return sql(
        dsn,
        "SELECT state, attempts, retry_base, result_ref FROM jobs.work_units "
        "WHERE job_id = %s ORDER BY position",
        (job_id,),
    )


class NoDrain:
    def active(self):
        return None


def test_job_state_idempotency_cancel_resume(service, engine):
    """Cancel and resume replay by Idempotency-Key, only from the states the contract allows."""
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("partial"), plans.add(PROJECT, units=2), "direct")
    engine.succeed(engine.acquire(), "artifacts://first")
    engine.fail(engine.acquire(), "permanent", "bad_input")
    assert jobs.get(job["id"])["state"] == "partial"

    resume = key("resume")
    first = jobs.resume(ACTOR, job["id"], resume)
    seen = events(dsn, job["id"])
    assert jobs.resume(ACTOR, job["id"], resume)["id"] == first["id"]  # replayed
    assert events(dsn, job["id"]) == seen  # no second transition
    assert unit_rows(dsn, job["id"]) == [
        ("succeeded", 1, 0, "artifacts://first"),
        ("pending", 1, 1, None),  # a new run with its own budget
    ]
    engine.succeed(engine.acquire(), "artifacts://second")
    assert jobs.get(job["id"])["state"] == "succeeded"
    rejected("transition_not_allowed", jobs.resume, ACTOR, job["id"], key("again"))

    other = jobs.create(ACTOR, PROJECT, key("cancel"), plans.add(PROJECT, units=2), "direct")
    cancel = key("cancel")
    jobs.request_cancel(ACTOR, other["id"], cancel)
    seen = events(dsn, other["id"])
    assert jobs.request_cancel(ACTOR, other["id"], cancel)["state"] == "cancelled"
    assert events(dsn, other["id"]) == seen
    rejected("transition_not_allowed", jobs.request_cancel, ACTOR, other["id"], key("late"))
    rejected("duplicate", jobs.request_cancel, ACTOR, job["id"], cancel)  # same key, other job
    rejected("transition_not_allowed", jobs.resume, ACTOR, other["id"], key("resume"))
    reconciled(dsn)


def test_small_messages_duplicate_redelivery_authoritative_state(service):
    """Messages carry identifiers only; duplicates and redeliveries never run work twice."""
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("small"), plans.add(PROJECT, units=1), "worker")
    published = []
    build_dispatcher(dsn, lambda kind, payload: published.append((kind, payload))).run_once()
    (envelope,) = [payload for kind, payload in published if kind == "TaskReady"]
    assert len(json.dumps(envelope).encode()) < 2048
    assert envelope["payload_ref"].startswith("plan://")  # a reference, never the data
    runs = []

    def handler(message, context):
        runs.append(message["attempt_id"])
        context()
        return f"artifacts://{message['work_unit_id']}"

    uow = PostgresJobsUnitOfWork(dsn)
    worker = Worker(
        Runner(Engine(uow, "worker-a", RetryPolicy(), 60), {"classic.match": handler}), NoDrain()
    )
    # A worker dies holding the lease: the redelivered copy finds the unit running.
    lost = Engine(uow, "worker-lost").claim(envelope)
    assert lost is not None
    assert worker.deliver(envelope) == "duplicate"
    expire(dsn, lost.unit_id)
    Engine(uow, "supervisor", RetryPolicy(backoff_base=1, jitter_ratio=0)).recover()
    time.sleep(1.1)  # the 1 s backoff of the supervisor policy
    published.clear()
    build_dispatcher(dsn, lambda kind, payload: published.append((kind, payload))).run_once()
    (retry,) = [payload for kind, payload in published if kind == "TaskReady"]
    assert worker.deliver(envelope) == "duplicate"  # the old message, delivered late
    assert worker.deliver(retry) == "ran"
    assert worker.deliver(retry) == "duplicate"  # and the new one twice
    assert runs == [retry["attempt_id"]]
    # PostgreSQL holds the truth: one expired attempt, one success, one result.
    assert sql(dsn, "SELECT state FROM jobs.attempts ORDER BY number") == [
        ("expired",),
        ("succeeded",),
    ]
    assert jobs.get(job["id"])["state"] == "succeeded"
    assert unit_rows(dsn, job["id"])[0][3] == f"artifacts://{envelope['work_unit_id']}"
    rejected("lease_lost", Engine(uow, "worker-lost").succeed, lost, "artifacts://x")
    reconciled(dsn)


def test_retry_classification_budget_idempotency_no_quality_relaxation(service, engine):
    """Only technical transient failures retry, within the budget, always with the same
    spec; what retries by itself is the failure taxonomy's decision (EPIC-030)."""
    jobs, plans, dsn = service
    transient = jobs.create(ACTOR, PROJECT, key("t"), plans.add(PROJECT, units=1), "direct")
    keys = []
    for _ in range(3):
        lease = engine.acquire()
        keys.append(lease.envelope["idempotency_key"])
        engine.fail(lease, "transient", "stage_timeout")
        ready_now(dsn)
    assert engine.acquire() is None  # the budget of 3 attempts is spent
    assert unit_rows(dsn, transient["id"])[0][:2] == ("failed", 3)
    assert len(set(keys)) == 3  # each try has its own idempotency key
    specs = sql(
        dsn,
        "SELECT DISTINCT a.spec_digest = u.spec_digest FROM jobs.attempts a "
        "JOIN jobs.work_units u ON u.id = a.work_unit_id WHERE u.job_id = %s",
        (transient["id"],),
    )
    assert specs == [(True,)]  # a retry never changes plan, parameters or quality profile

    permanent = jobs.create(ACTOR, PROJECT, key("p"), plans.add(PROJECT, units=1), "direct")
    engine.fail(engine.acquire(), "permanent", "bad_input")
    assert unit_rows(dsn, permanent["id"])[0][:2] == ("failed", 1)

    # EPIC-030 (REQ-EPIC-016): the failure taxonomy decides what retries by itself. A
    # scientific failure, or a code the taxonomy does not know, never retries automatically,
    # even when the handler calls it transient: only a new versioned attempt may change it.
    for label, code in (("s", "too_few_correspondences"), ("u", "codigo_inventado")):
        science = jobs.create(ACTOR, PROJECT, key(label), plans.add(PROJECT, units=1), "direct")
        engine.fail(engine.acquire(), "transient", code)
        ready_now(dsn)
        assert engine.acquire() is None
        assert unit_rows(dsn, science["id"])[0][:2] == ("failed", 1)

    poison = jobs.create(ACTOR, PROJECT, key("x"), plans.add(PROJECT, units=1), "direct")
    Runner(engine, {}).run_once()  # unknown kind
    assert sql(
        dsn, "SELECT state, failure_code FROM jobs.work_units WHERE job_id = %s", (poison["id"],)
    ) == [("quarantined", "unknown_kind")]
    rejected("transition_not_allowed", jobs.resume, ACTOR, poison["id"], key("resume"))
    assert jobs.get(poison["id"])["state"] == "failed"

    # A resume grants a fresh budget to the transient unit, with the same spec again.
    jobs.resume(ACTOR, transient["id"], key("resume"))
    engine.succeed(engine.acquire(), "artifacts://after-resume")
    assert unit_rows(dsn, transient["id"])[0] == ("succeeded", 4, 3, "artifacts://after-resume")
    assert sql(
        dsn,
        "SELECT count(DISTINCT a.spec_digest) FROM jobs.attempts a "
        "JOIN jobs.work_units u ON u.id = a.work_unit_id WHERE u.job_id = %s",
        (transient["id"],),
    ) == [(1,)]
    reconciled(dsn)


def test_cooperative_cancel_containment_no_partial_publish(service):
    """Cancellation stops at safe points, contains what ignores it and publishes no partial."""
    jobs, plans, dsn = service
    engine = Engine(PostgresJobsUnitOfWork(dsn), "worker", RetryPolicy(), 60, cancel_timeout=1)
    job = jobs.create(ACTOR, PROJECT, key("cancel"), plans.add(PROJECT, units=4), "direct")
    engine.succeed(engine.acquire(), "artifacts://done")  # finished before the request
    cooperative, stuck = engine.acquire(), engine.acquire()
    engine.save_checkpoint(cooperative, COMPAT, "checkpoints://half", CONTENT)
    jobs.request_cancel(ACTOR, job["id"], key("cancel"))
    assert engine.heartbeat(cooperative) is True  # the safe point sees the request
    engine.stop(cooperative)
    assert engine.contain() == 0  # inside the cooperative window
    time.sleep(1.2)
    assert engine.contain() == 1
    rejected("lease_lost", engine.succeed, stuck, "artifacts://late")
    rejected("lease_lost", engine.save_checkpoint, stuck, COMPAT, "checkpoints://late", CONTENT)
    assert [row[0] for row in unit_rows(dsn, job["id"])] == [
        "succeeded",
        "cancelled",
        "cancelled",
        "cancelled",  # never started
    ]
    assert sql(dsn, "SELECT result_ref FROM jobs.work_units WHERE result_ref IS NOT NULL") == [
        ("artifacts://done",)
    ]
    assert sql(dsn, "SELECT state, failure_code FROM jobs.attempts ORDER BY started_at") == [
        ("succeeded", None),
        ("cancelled", None),
        ("cancelled", "cancel_timeout"),
    ]
    assert jobs.get(job["id"])["state"] == "partial"  # the finished unit keeps its result
    reconciled(dsn)
