"""STORY-0093 (#205): resilience of the REST and SSE of jobs (REQ-RUN-007).

Concurrent repeats of a command commit once, idempotency survives a restart of the
app, and a database fault fails closed: Problem Details on the REST, a closed stream
on SSE, and polling reconciles once the database is back.
"""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
from conftest import Api, key
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    build_invariants,
)
from test_sse import auth, events_only, parse, sse


def concurrently(call, n=8):
    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(lambda _i: call(), range(n)))


def events(api, job_id, kind):
    return api.env.sql(
        "SELECT count(*) FROM jobs.job_events WHERE job_id = %s AND type = %s", (job_id, kind)
    )[0][0]


def reconciled(api):
    report = build_invariants(api.env.dsn).run()
    assert report["ok"], report


def test_epic_017_resiliencia_concurrent_creates_with_one_key_commit_once(api):
    project = api.project(editor="editor")
    plan, idempotency = api.plans.add(project, 2), key()
    responses = concurrently(
        lambda: api.create("editor", project, idempotency=idempotency, plan=plan)
    )
    assert {r.status_code for r in responses} == {201}, [r.body for r in responses]
    assert len({r.json()["data"]["jobId"] for r in responses}) == 1
    assert api.env.sql("SELECT count(*) FROM jobs.jobs") == [(1,)]
    assert api.env.sql("SELECT count(*) FROM jobs.work_units") == [(2,)]
    reconciled(api)


def test_epic_017_resiliencia_concurrent_cancel_and_resume_transition_once(api):
    project = api.project(editor="editor")
    job = api.create("editor", project, units=2).json()["data"]["jobId"]
    engine = build_engine(api.env.dsn, "worker")
    engine.succeed(engine.acquire(), "artifacts://done")
    engine.fail(engine.acquire(), "permanent", "bad_input")
    resume = key()
    answers = concurrently(
        lambda: api.http.post(f"/api/v1/jobs/{job}/resume", headers=api.headers("editor", resume))
    )
    assert {r.status_code for r in answers} == {202}
    assert api.env.sql("SELECT state FROM jobs.jobs") == [("queued",)]
    queued = api.env.sql(
        "SELECT count(*) FROM jobs.job_events WHERE type = 'JobStateChanged' "
        "AND payload->>'to' = 'queued'"
    )
    assert queued == [(1,)]  # one resume, however many repeats
    cancel = key()
    answers = concurrently(
        lambda: api.http.post(f"/api/v1/jobs/{job}/cancel", headers=api.headers("editor", cancel))
    )
    assert {r.status_code for r in answers} == {202}
    assert events(api, job, "JobCancelRequested") == 1
    assert api.env.sql("SELECT state FROM jobs.jobs") == [("partial",)]  # done unit kept
    reconciled(api)


def test_epic_017_resiliencia_idempotency_survives_a_restart(api):
    project = api.project(editor="editor")
    plan, idempotency = api.plans.add(project, 1), key()
    first = api.create("editor", project, idempotency=idempotency, plan=plan).json()["data"]
    restarted = Api(api.env, api.plans)  # a new process: nothing kept in memory
    again = restarted.create("editor", project, idempotency=idempotency, plan=plan)
    assert again.status_code == 201 and again.json()["data"]["jobId"] == first["jobId"]
    other = restarted.create("editor", project, idempotency=idempotency)  # other payload
    assert other.status_code == 409 and other.json()["code"] == "conflict"
    assert api.env.sql("SELECT count(*) FROM jobs.jobs") == [(1,)]


class JobsTableAway:
    """Fault injection: the jobs table disappears for the BC-010 queries."""

    def __init__(self, dsn):
        self.dsn = dsn

    def __enter__(self):
        with psycopg.connect(self.dsn) as connection:
            connection.execute("ALTER TABLE jobs.jobs RENAME TO jobs_away")
        return self

    def __exit__(self, *_):
        with psycopg.connect(self.dsn) as connection:
            connection.execute("ALTER TABLE jobs.jobs_away RENAME TO jobs")


def test_epic_017_resiliencia_database_fault_fails_closed_on_the_rest(api):
    project = api.project(editor="editor")
    job = api.create("editor", project).json()["data"]["jobId"]
    with JobsTableAway(api.env.dsn):
        for response in (
            api.http.get(f"/api/v1/jobs/{job}", headers=api.headers("editor")),
            api.http.get(f"/api/v1/jobs/{job}/events", headers=api.headers("editor")),
            api.http.post(f"/api/v1/jobs/{job}/cancel", headers=api.headers("editor", key())),
            api.create("editor", project),
        ):
            assert response.status_code == 500, response.body
            assert response.headers["content-type"].startswith("application/problem+json")
            assert response.json() == {
                "type": "https://dsgeorref.local/problems/internal_error",
                "title": "internal error",
                "status": 500,
                "code": "internal_error",
            }  # nothing of the failure leaks
    read = api.http.get(f"/api/v1/jobs/{job}", headers=api.headers("editor"))
    assert read.status_code == 200 and read.json()["data"]["state"] == "queued"
    assert events(api, job, "JobCancelRequested") == 0  # the failed command left nothing
    reconciled(api)


def test_epic_017_resiliencia_database_fault_closes_the_stream(fast):
    """The stream ends without an invented frame; polling afterwards reconciles."""
    project = fast.project(editor="editor")
    job = fast.create("editor", project, units=2).json()["data"]["jobId"]
    path = f"/api/v1/jobs/{job}/events"
    fault = JobsTableAway(fast.env.dsn)

    def first_frame(frames):
        if events_only(frames) and not getattr(fault, "on", False):
            fault.on = True
            fault.__enter__()
        return False

    started = time.monotonic()
    try:
        status, _h, body = asyncio.run(
            sse(fast.http.app, path, auth(fast, "editor"), stop=first_frame, budget=5)
        )
    finally:
        if getattr(fault, "on", False):
            fault.__exit__()
    elapsed = time.monotonic() - started
    frames = events_only(parse(body))
    assert status == 200 and [f["id"] for f in frames] == ["1"]
    assert elapsed < 1.5  # closed by the fault, well before the 2 s maximum duration
    engine = build_engine(fast.env.dsn, "worker")
    for _ in range(2):
        engine.succeed(engine.acquire())
    tail = fast.http.get(f"{path}?afterSequence=1", headers=fast.headers("editor")).json()
    sequences = [1] + [e["sequence"] for e in tail["items"]]
    assert sequences == list(range(1, len(sequences) + 1))
    assert json.loads(frames[0]["data"])["type"] == "JobCreated"
    reconciled(fast)
