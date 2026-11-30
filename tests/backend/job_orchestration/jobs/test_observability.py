"""EPIC-069 Lote 2 (#233): the scheduler's metrics and the job timeline (REQ-SMO-001).

Metrics come from PostgreSQL with labels from closed sets only (Owner decision 2): a kind the
resource profile does not declare counts as `other`, and no id ever becomes a label. The
job's events and its attempt timeline join on unitId and attemptId.
"""

import json
import re
import uuid

import psycopg
import pytest
from conftest import seed_capacity
from dsgeorref.contexts.job_orchestration.adapters.jobs.observing import observability_profile
from dsgeorref.contexts.job_orchestration.adapters.jobs.postgres import PostgresJobsUnitOfWork
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_document,
    snapshot_source,
)
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor
from dsgeorref.contexts.job_orchestration.application.jobs.observability import SchedulerMetrics
from dsgeorref.contexts.job_orchestration.domain.jobs.governor import ResourceProfile
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError, Plan, UnitSpec
from dsgeorref.contexts.job_orchestration.domain.jobs.observability import ObservabilityProfile

ACTOR = uuid.uuid4()
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
DECLARED = "geo.match"


def sql(dsn, query, values=()):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(query, values)
        return cursor.fetchall() if cursor.description else None


def create(service, project, images, kind):
    jobs, plans, _dsn = service
    plan_id = uuid.uuid4()
    units = tuple(
        UnitSpec(kind, f"plan://{plan_id}/{image}", "standard", item=image) for image in images
    )
    plans.known[(project, plan_id)] = Plan(plan_id, "1.0.0", units)
    return jobs.create(ACTOR, project, f"observe-{uuid.uuid4().hex}", plan_id, "direct")


def profile():
    document = resource_document()
    document["kinds"][DECLARED] = dict(document["classes"]["standard"])
    return ResourceProfile.load(document)


def events(dsn, job_id):
    rows = sql(
        dsn,
        "SELECT payload FROM jobs.job_events WHERE job_id = %s "
        "AND type = 'WorkUnitStateChanged' ORDER BY sequence",
        (job_id,),
    )
    return [payload for (payload,) in rows]


def test_scheduler_low_cardinality_metrics_correlated_event_ledger_and_timeline(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn, cores=2)  # one standard stage at a time: the order is the timeline
    resources = profile()
    governor = Governor(resources, snapshot_source(dsn), cache_seconds=0)
    engine = build_engine(dsn, "observe", governor=governor)
    metrics = SchedulerMetrics(PostgresJobsUnitOfWork(dsn), resources, observability_profile())
    projects = [uuid.uuid4() for _ in range(5)]
    declared = create(service, projects[0], ["a", "b"], DECLARED)
    # Many projects and many undeclared kinds: none of them may add a series.
    others = [create(service, p, ["x"], f"plan.kind.{n}") for n, p in enumerate(projects[1:])]
    first = engine.acquire()
    assert first.job_id == declared["id"]
    sql(
        dsn,
        "UPDATE jobs.work_units SET lease_expires_at = now() - interval '1 second', "
        "revision = revision + 1 WHERE id = %s",
        (first.unit_id,),
    )
    engine.recover()  # the first attempt is lost; its stage retries later
    finished = []
    while (lease := engine.acquire()) is not None:
        engine.succeed(lease, f"artifacts://{lease.unit_id}")
        finished.append(lease)
    sql(
        dsn,
        "UPDATE jobs.work_units SET not_before = now(), revision = revision + 1 "
        "WHERE state = 'pending'",
    )
    while (lease := engine.acquire()) is not None:
        engine.succeed(lease, f"artifacts://{lease.unit_id}")
        finished.append(lease)
    # An open job with one stage done and one running, another that waits for the cpu, and a
    # waiting image that is then paused: it no longer counts as waiting.
    running = create(service, projects[1], ["r0", "r1"], DECLARED)
    engine.succeed(engine.acquire(), "artifacts://r0")
    waiting = create(service, projects[2], ["w"], "plan.kind.late")
    paused = create(service, projects[3], ["p"], "plan.kind.late")
    held = engine.acquire()
    assert held.job_id == running["id"] and engine.acquire() is None
    (item,), _ = jobs.items(paused["id"], 0, 10)
    jobs.pause_item(ACTOR, paused["id"], item["id"], f"pause-{uuid.uuid4().hex}")

    read = metrics.read()
    text = json.dumps(read)
    # Low cardinality: no id of any job, project, unit or attempt is in the metrics.
    assert UUID.findall(text) == []
    assert {row["kind"] for row in read["attempts"]} == {DECLARED, "other"}
    succeeded = {r["kind"]: r["count"] for r in read["attempts"] if r["state"] == "succeeded"}
    assert succeeded == {DECLARED: 3, "other": len(others)}
    expired = [r for r in read["attempts"] if r["state"] == "expired"]
    assert [(r["kind"], r["count"]) for r in expired] == [(DECLARED, 1)]
    assert all(r["p50Seconds"] is not None and r["p50Seconds"] >= 0 for r in read["attempts"])
    # Only what is still to run counts: r0 succeeded and is not a stage of this list.
    assert read["stages"] == [
        {"resourceClass": "standard", "state": "pending", "count": 2},
        {"resourceClass": "standard", "state": "running", "count": 1},
    ]
    # Open jobs: the two waiting have not started yet, the other runs.
    assert read["jobs"] == [
        {"state": "queued", "paused": False, "count": 2},
        {"state": "running", "paused": False, "count": 1},
    ]
    (wait,) = read["waiting"]
    assert (wait["resourceClass"], wait["reason"], wait["stages"]) == ("standard", "cpu", 1)
    assert wait["p50Seconds"] >= 0 and wait["maxSeconds"] >= wait["p50Seconds"]
    assert read["windowSeconds"] == observability_profile().window_seconds
    waits = sql(
        dsn,
        "SELECT count(*) FROM jobs.work_units WHERE job_id = %s AND wait_reason = 'cpu'",
        (waiting["id"],),
    )
    assert waits == [(1,)]

    # The timeline: the job's attempts by start, joined to its events by attemptId.
    timeline, following = jobs.attempts(declared["id"], 0, 200)
    assert following is None
    # Image a's first attempt expired, b ran, then a's retry (its attempt 2).
    assert [(a["item_key"], a["number"], a["state"]) for a in timeline] == [
        ("a", 1, "expired"),
        ("b", 1, "succeeded"),
        ("a", 2, "succeeded"),
    ]
    assert [a["started_at"] for a in timeline] == sorted(a["started_at"] for a in timeline)
    assert all(a["priority"] == "normal" and a["kind"] == DECLARED for a in timeline)
    moves = events(dsn, declared["id"])
    for attempt in timeline:
        mine = [e for e in moves if e.get("attemptId") == str(attempt["id"])]
        # Into running and out of it, each naming the attempt and its unit.
        assert [(e["from"], e["to"]) for e in mine] == [
            ("pending", "running"),
            ("running", "pending" if attempt["state"] == "expired" else "succeeded"),
        ]
        assert {e["unitId"] for e in mine} == {str(attempt["work_unit_id"])}
        assert {e["attempt"] for e in mine} == {attempt["number"]}
    # A running attempt is on the timeline already, with only its start as an event.
    done, now_running = jobs.attempts(running["id"], 0, 200)[0]
    assert (done["state"], now_running["state"], now_running["finished_at"]) == (
        "succeeded",
        "running",
        None,
    )
    correlated = [(e["attemptId"], e["to"]) for e in events(dsn, running["id"]) if "attemptId" in e]
    assert correlated == [
        (str(done["id"]), "running"),
        (str(done["id"]), "succeeded"),
        (str(now_running["id"]), "running"),
    ]


def test_the_timeline_is_paged(service):
    jobs, _plans, dsn = service
    seed_capacity(dsn)
    engine = build_engine(dsn, "observe-page")
    job = create(service, uuid.uuid4(), ["a", "b", "c"], DECLARED)
    for _ in range(3):
        engine.succeed(engine.acquire(), "artifacts://x")
    page, following = jobs.attempts(job["id"], 0, 2)
    assert len(page) == 2 and following == 2
    rest, following = jobs.attempts(job["id"], 2, 2)
    assert len(rest) == 1 and following is None
    assert len({row["id"] for row in page + rest}) == 3
    with pytest.raises(JobError):
        jobs.attempts(job["id"], -1, 2)
    with pytest.raises(JobError):
        jobs.attempts(job["id"], 0, 201)
    with pytest.raises(JobError) as missing:
        jobs.attempts(uuid.uuid4(), 0, 2)
    assert missing.value.code == "job_not_found"


@pytest.mark.parametrize(
    "metrics",
    [
        {"window_seconds": 59, "other_kind": "other"},
        {"window_seconds": 86401, "other_kind": "other"},
        {"window_seconds": True, "other_kind": "other"},
        {"window_seconds": 3600, "other_kind": "misc"},
        {"window_seconds": 3600},
    ],
)
def test_an_untrusted_observability_profile_is_refused(metrics):
    with pytest.raises(JobError):
        ObservabilityProfile.load({"metrics": metrics})
