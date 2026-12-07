"""STORY-0082/0083 (#194, #195): retry only for classified transient failures (REQ-EPIC-016).

Jittered backoff, a budget per run that a resume restarts, and an attempt spec that a
retry never changes.
"""

import copy
import json

import psycopg
import pytest
from conftest import ACTOR, PROJECT, expire, key, ready_now, rejected, sql
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import CONTRACT, build_engine
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, RetryPolicy

DOCUMENT = json.loads(CONTRACT.read_text(encoding="utf-8"))


@pytest.mark.parametrize("attempts", (1, 2, 3, 4, 7))
@pytest.mark.parametrize("draw", (0.0, 0.25, 0.5, 0.75, 0.999999))
def test_backoff_jitter_stays_inside_the_contract(attempts, draw):
    policy = RetryPolicy.load(DOCUMENT["retry"], uniform=lambda: draw)
    ratio, base, cap = 0.2, 5, 300
    nominal = min(cap, base * 2 ** (attempts - 1))
    delay = policy.backoff(attempts)
    assert max(1, round(nominal * (1 - ratio))) <= delay <= min(cap, round(nominal * (1 + ratio)))
    assert 1 <= delay <= cap


def test_jitter_spreads_retries():
    draws = iter([0.0, 0.999999])
    policy = RetryPolicy.load(DOCUMENT["retry"], uniform=lambda: next(draws))
    assert policy.backoff(2) < policy.backoff(2)  # 8 s and 12 s, not the same instant


@pytest.mark.parametrize("ratio", (-0.1, 1, 1.5, "0.2", None))
def test_untrusted_jitter_fails_closed(ratio):
    document = copy.deepcopy(DOCUMENT["retry"])
    document["jitter"]["ratio"] = ratio
    with pytest.raises(JobError):
        RetryPolicy.load(document)


@pytest.mark.parametrize("failure_class", ("permanent", "poison"))
def test_only_transient_failures_retry(failure_class):
    state, delay = RetryPolicy(uniform=lambda: 0.5).decide(failure_class, 1)
    assert state in {"failed", "quarantined"} and delay == 0


def test_req_epic_016_budget_per_run_and_resume(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("budget"), plans.add(PROJECT, units=1), "direct")
    for _ in range(2):
        engine.fail(engine.acquire(), "transient", "stage_timeout")
        ready_now(dsn)
    assert engine.fail(engine.acquire(), "transient", "stage_timeout")["state"] == "failed"
    jobs.resume(ACTOR, job["id"], key("resume"))
    assert sql(dsn, "SELECT attempts, retry_base FROM jobs.work_units") == [(3, 3)]
    # The resumed run has its own budget: a transient failure retries again.
    engine.fail(engine.acquire(), "transient", "stage_timeout")
    assert sql(dsn, "SELECT state, attempts FROM jobs.work_units") == [("pending", 4)]
    ready_now(dsn)
    assert engine.succeed(engine.acquire())["state"] == "succeeded"


def test_retry_budget_moves_only_on_resume(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("base"), plans.add(PROJECT, units=1), "direct")
    engine.fail(engine.acquire(), "transient", "stage_timeout")
    with pytest.raises(psycopg.errors.CheckViolation, match="retry budget"):
        sql(
            dsn,
            "UPDATE jobs.work_units SET retry_base = attempts, revision = revision + 1",
        )


def test_attempts_repeat_the_unit_spec(service, engine):
    jobs, plans, dsn = service
    jobs.create(ACTOR, PROJECT, key("spec"), plans.add(PROJECT, units=1), "direct")
    first = engine.acquire()
    expire(dsn, first.unit_id)
    engine.recover()  # lease_expired counts as transient
    ready_now(dsn)
    engine.fail(engine.acquire(), "transient", "stage_timeout")
    ready_now(dsn)
    engine.succeed(engine.acquire())
    (unit_spec,) = sql(dsn, "SELECT spec_digest FROM jobs.work_units")
    specs = sql(dsn, "SELECT DISTINCT spec_digest FROM jobs.attempts")
    assert specs == [unit_spec] and len(unit_spec[0]) == 64
    assert sql(dsn, "SELECT count(*) FROM jobs.attempts") == [(3,)]


def test_spec_is_computed_by_the_database_and_never_changes(service, engine):
    jobs, plans, dsn = service
    job = jobs.create(ACTOR, PROJECT, key("immutable"), plans.add(PROJECT, units=1), "direct")
    (row,) = sql(
        dsn,
        "SELECT u.spec_digest, jobs.unit_spec_digest(u.job_id, u.kind, u.payload_ref, "
        "u.resource_class) FROM jobs.work_units u WHERE u.job_id = %s",
        (job["id"],),
    )
    assert row[0] == row[1]
    with pytest.raises(psycopg.errors.CheckViolation, match="spec is immutable"):
        sql(
            dsn,
            "UPDATE jobs.work_units SET spec_digest = repeat('0', 64), revision = revision + 1",
        )
    lease = engine.acquire()
    with pytest.raises(psycopg.errors.CheckViolation, match="leaves running exactly once"):
        sql(
            dsn,
            "UPDATE jobs.attempts SET spec_digest = repeat('0', 64) WHERE id = %s",
            (lease.attempt_id,),
        )


def test_a_new_plan_version_is_a_new_spec(service):
    """An algorithmic change is a new plan version, so never a retry of the old spec."""
    jobs, plans, dsn = service
    plan = plans.add(PROJECT, units=1)
    first = jobs.create(ACTOR, PROJECT, key("v1"), plan, "direct")
    original = plans.known[(PROJECT, plan)]
    plans.known[(PROJECT, plan)] = type(original)(plan, "2.0.0", original.units)
    second = jobs.create(ACTOR, PROJECT, key("v2"), plan, "direct")
    specs = sql(
        dsn,
        "SELECT job_id, spec_digest FROM jobs.work_units WHERE job_id IN (%s, %s)",
        (first["id"], second["id"]),
    )
    assert len({spec for _job, spec in specs}) == 2


def test_engine_rejects_an_unknown_contract_version(jobs_db, monkeypatch, tmp_path):
    from dsgeorref.contexts.job_orchestration.adapters.jobs import runtime

    changed = tmp_path / "state-machine.json"
    changed.write_text(json.dumps({**DOCUMENT, "version": "9.0.0"}), encoding="utf-8")
    monkeypatch.setattr(runtime, "CONTRACT", changed)
    rejected("invalid_input", build_engine, jobs_db, "w")
