"""EPIC-069 Lote 3 (#233): progress per stage and the ETA (REQ-SMO-002, REQ-BEX-009).

The ETA is a range with a confidence, from the observed duration of stages of the same kind
on this machine (Owner decision 3). With too few samples, or while the job is paused, it is
unknown: never a guess. It is computed when read, so it follows every change of plan.
"""

import uuid

import pytest
from conftest import seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.observing import build_progress, eta_profile
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.job_orchestration.application.jobs.observability import JobProgress
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec
from dsgeorref.contexts.job_orchestration.domain.jobs.observability import (
    EtaProfile,
    Remaining,
    Sample,
    estimate,
)

ACTOR = uuid.uuid4()
PROFILE = EtaProfile(window_seconds=3600, min_samples=3, medium_samples=5, high_samples=10)


def key():
    return f"progress-{uuid.uuid4().hex}"


# The estimate --------------------------------------------------------------------------------


def test_the_range_uses_p50_with_the_window_and_p95_with_what_runs_now():
    remaining = [Remaining("a"), Remaining("a"), Remaining("a"), Remaining("b")]
    samples = {"a": Sample(4, 10.0, 30.0), "b": Sample(12, 20.0, 40.0)}
    eta = estimate(PROFILE, remaining, samples, running_now=1, slots=2)
    # low: (3 x 10 + 20) / 2 stages at once; high: (3 x 30 + 40) / 1 stage at once.
    assert (eta.state, eta.low_seconds, eta.high_seconds) == ("known", 25.0, 130.0)
    assert (eta.confidence, eta.samples) == ("low", 4)  # the weakest kind decides


def test_a_running_stage_counts_what_it_has_left():
    remaining = [Remaining("a", running_seconds=8.0), Remaining("a", running_seconds=50.0)]
    eta = estimate(PROFILE, remaining, {"a": Sample(10, 10.0, 30.0)}, running_now=2, slots=8)
    # low: (2 + 0) / 2; high: (22 + 0) / 2. Parallelism never exceeds the stages left.
    assert (eta.low_seconds, eta.high_seconds, eta.confidence) == (1.0, 11.0, "high")


@pytest.mark.parametrize(("count", "level"), [(3, "low"), (4, "low"), (5, "medium"), (10, "high")])
def test_the_confidence_grows_with_the_samples(count, level):
    eta = estimate(PROFILE, [Remaining("a")], {"a": Sample(count, 1.0, 2.0)}, 0, 1)
    assert eta.confidence == level


def test_the_eta_is_unknown_rather_than_invented():
    one = [Remaining("a"), Remaining("b")]
    few = estimate(PROFILE, one, {"a": Sample(9, 1.0, 2.0), "b": Sample(2, 1.0, 2.0)}, 0, 4)
    assert (few.state, few.reason, few.low_seconds, few.samples) == (
        "unknown",
        "insufficient_samples",
        None,
        2,
    )
    none = estimate(PROFILE, one, {"a": Sample(9, 1.0, 2.0)}, 0, 4)
    assert (none.state, none.reason, none.samples) == ("unknown", "insufficient_samples", 0)
    paused = estimate(PROFILE, one, {"a": Sample(9, 1, 2), "b": Sample(9, 1, 2)}, 0, 4, True)
    assert (paused.state, paused.reason) == ("unknown", "paused")
    done = estimate(PROFILE, [], {}, 0, 4, True)
    assert (done.state, done.low_seconds, done.high_seconds) == ("done", 0.0, 0.0)


@pytest.mark.parametrize(
    "eta",
    [
        {"window_seconds": 3600, "min_samples": 0, "medium_samples": 5, "high_samples": 10},
        {"window_seconds": 3600, "min_samples": 6, "medium_samples": 5, "high_samples": 10},
        {"window_seconds": 3600, "min_samples": 3, "medium_samples": 11, "high_samples": 10},
        {"window_seconds": 30, "min_samples": 3, "medium_samples": 5, "high_samples": 10},
        {"window_seconds": 3600, "min_samples": True, "medium_samples": 5, "high_samples": 10},
        {"window_seconds": 3600, "min_samples": 3, "medium_samples": 5},
    ],
)
def test_an_untrusted_eta_profile_is_refused(eta):
    with pytest.raises(JobError):
        EtaProfile.load({"eta": eta})


def test_the_repository_profile_declares_the_eta():
    profile = eta_profile()
    assert (profile.min_samples, profile.medium_samples, profile.high_samples) == (5, 20, 100)
    assert profile.window_seconds == 86400


# On PostgreSQL -------------------------------------------------------------------------------


def create(service, images, stages=2, kind="geo.match", project=None):
    jobs, plans, _dsn = service
    plan_id, project = uuid.uuid4(), project or uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}/{stage}", "standard", item=image)
        for image in images
        for stage in range(stages)
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, project, key(), plan_id, "direct")


def run(engine, count):
    for _ in range(count):
        lease = engine.acquire()
        engine.succeed(lease, f"artifacts://{lease.unit_id}")


def test_stage_work_units_progress_eta_range_confidence_replanning_and_unknown_state(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn)
    engine = build_engine(dsn, "progress")
    progress = JobProgress(PostgresJobsUnitOfWork(dsn), PROFILE, slots=8)
    job = create(service, ["a", "b", "c", "d", "e"])
    # Progress by work units per stage; no sample yet, so the ETA is unknown.
    before = progress.read(job["id"])
    assert before["stages"] == [
        {"stage": 0, "total": 5, "done": 0, "running": 0, "pending": 5, "blocked": 0},
        {"stage": 1, "total": 5, "done": 0, "running": 0, "pending": 0, "blocked": 5},
    ]
    assert (before["eta"]["state"], before["eta"]["reason"]) == ("unknown", "insufficient_samples")
    assert before["eta"]["lowSeconds"] is None and before["eta"]["confidence"] is None
    # Three stages done: enough samples for a range with low confidence.
    run(engine, 3)
    known = progress.read(job["id"])
    eta = known["eta"]
    assert (eta["state"], eta["confidence"], eta["samples"]) == ("known", "low", 3)
    assert 0 <= eta["lowSeconds"] <= eta["highSeconds"]
    # The queue follows the plan: a0, then a1 (unblocked by a0), then b0.
    assert [(s["done"], s["blocked"]) for s in known["stages"]] == [(2, 0), (1, 3)]
    assert known["throughputPerHour"] == 3.0  # three stages in the one-hour window
    assert known["progress"] == pytest.approx(3 / 10)
    # b1 succeeds; c0 fails for good. The image c ends, so its blocked c1 counts as done and
    # is not work left; and a failed attempt is not a sample of how long the kind takes.
    run(engine, 1)
    engine.fail(engine.acquire(), "permanent", "bad_input")
    ended = progress.read(job["id"])
    assert [(s["done"], s["pending"], s["blocked"]) for s in ended["stages"]] == [
        (3, 2, 0),
        (3, 0, 2),
    ]
    assert (ended["eta"]["samples"], ended["eta"]["confidence"]) == (4, "low")
    known = ended
    # Replanning: cancelling a waiting image leaves less to do, read at once.
    items, _ = jobs.items(job["id"], 0, 10)
    (first, *_rest) = [item for item in items if item["state"] == "pending"]
    jobs.cancel_item(ACTOR, job["id"], first["id"], key())
    after = progress.read(job["id"])
    left = sum(s["pending"] + s["running"] + s["blocked"] for s in after["stages"])
    assert left < sum(s["pending"] + s["running"] + s["blocked"] for s in known["stages"])
    assert after["eta"]["highSeconds"] <= eta["highSeconds"]
    # A paused job has no ETA; resumed, it has one again.
    jobs.pause(ACTOR, job["id"], key())
    paused = progress.read(job["id"])["eta"]
    assert (paused["state"], paused["reason"]) == ("unknown", "paused")
    jobs.resume(ACTOR, job["id"], key())
    assert progress.read(job["id"])["eta"]["state"] == "known"
    # Done: nothing left, the ETA says so.
    while (lease := engine.acquire()) is not None:
        engine.succeed(lease, "artifacts://x")
    final = progress.read(job["id"])
    assert final["eta"] == {
        "state": "done",
        "reason": None,
        "lowSeconds": 0.0,
        "highSeconds": 0.0,
        "confidence": None,
        "samples": 0,
        "windowSeconds": 3600,
    }
    assert all(s["pending"] + s["running"] + s["blocked"] == 0 for s in final["stages"])
    with pytest.raises(JobError) as missing:
        progress.read(uuid.uuid4())
    assert missing.value.code == "job_not_found"


def test_the_repository_composition_reads_progress(service):
    _jobs, _plans, dsn = service
    job = create(service, ["a"], stages=1)
    shown = build_progress(dsn).read(job["id"])
    assert shown["eta"]["windowSeconds"] == 86400
    assert shown["eta"]["state"] == "unknown"
