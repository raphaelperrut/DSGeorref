"""STORY-0092 (#204): SSE and polling reconcile on one persisted sequence (REQ-WORKER-008).

The development app is called in-process over ASGI with a streaming client that can
disconnect. The stream profile is shortened through a copy of the rest-sse contract.
"""

import asyncio
import json
import threading
import time
import uuid

import pytest
from conftest import Api
from dsgeorref.contexts.job_orchestration.adapters.http import runtime
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine

FAST = {"poll_interval_seconds": 0.05, "heartbeat_seconds": 0.2, "max_duration_seconds": 2}
# One read per stream every 0.5 s, like production at a shorter scale.
STEADY = {"poll_interval_seconds": 0.5, "heartbeat_seconds": 0.5, "max_duration_seconds": 3}


def shortened(api, monkeypatch, tmp_path, profile):
    contract = json.loads(runtime.SURFACE.read_text(encoding="utf-8"))
    contract["sse"].update(profile)
    path = tmp_path / "rest-sse.json"
    path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setattr(runtime, "SURFACE", path)
    return Api(api.env, api.plans)


@pytest.fixture
def fast(api, monkeypatch, tmp_path):
    return shortened(api, monkeypatch, tmp_path, FAST)


@pytest.fixture
def steady(api, monkeypatch, tmp_path):
    return shortened(api, monkeypatch, tmp_path, STEADY)


def parse(text):
    """SSE frames as dicts; comment frames become {"comment": ...}."""
    frames = []
    for block in text.split("\n\n"):
        if not block:
            continue
        fields = {}
        for line in block.split("\n"):
            name, _, value = line.partition(": ")
            fields["comment" if name == "" else name] = value
        frames.append(fields)
    return frames


async def sse(app, path, headers=(), *, stop=None, budget=10.0):
    """Stream until the server closes, `stop(frames)` is true (then disconnect) or budget."""
    url, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": url,
        "raw_path": url.encode(),
        "query_string": query.encode(),
        "headers": [(b"accept", b"text/event-stream")]
        + [(k.lower().encode(), v.encode()) for k, v in headers],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
    }
    gone, started, state = asyncio.Event(), {}, {"first": True, "body": ""}

    async def receive():
        if state["first"]:
            state["first"] = False
            return {"type": "http.request", "body": b"", "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            started.update(message)
        elif message["type"] == "http.response.body":
            state["body"] += message.get("body", b"").decode()
            if stop is not None and stop(parse(state["body"])):
                gone.set()

    task = asyncio.ensure_future(app(scope, receive, send))
    try:
        await asyncio.wait_for(asyncio.shield(task), budget)
    except TimeoutError:
        gone.set()
        await task
    headers_out = {k.decode(): v.decode() for k, v in started.get("headers", [])}
    return started.get("status"), headers_out, state["body"]


def events_only(frames):
    return [f for f in frames if "id" in f]


def auth(api, who):
    return list(api.headers(who).items())


def run_job(api, units, gap=0.0):
    engine = build_engine(api.env.dsn, "worker")
    for _ in range(units):
        lease = engine.acquire()
        time.sleep(gap)
        engine.succeed(lease, f"artifacts://{lease.unit_id}")


def test_epic_017_superficie_sse_replays_the_persisted_sequence(fast):
    project = fast.project(editor="editor")
    job = fast.create("editor", project, units=2).json()["data"]["jobId"]
    run_job(fast, 2)
    status, headers, body = asyncio.run(
        sse(fast.http.app, f"/api/v1/jobs/{job}/events", auth(fast, "editor"))
    )
    assert status == 200 and headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache" and headers["x-accel-buffering"] == "no"
    streamed = [json.loads(f["data"]) for f in events_only(parse(body))]
    polled = fast.http.get(f"/api/v1/jobs/{job}/events", headers=fast.headers("editor")).json()
    assert streamed == polled["items"]  # one sequence, two representations
    assert [int(f["id"]) for f in events_only(parse(body))] == [e["sequence"] for e in streamed]
    assert {f["event"] for f in events_only(parse(body))} >= {"JobCreated", "JobStateChanged"}


def test_req_worker_008_progress_reconciles_between_sse_and_polling(fast):
    """A client loses the stream mid-job, resumes by Last-Event-ID and by polling: the
    union is the whole persisted sequence, nothing lost, nothing twice, progress
    monotonic."""
    project = fast.project(editor="editor")
    job = fast.create("editor", project, units=4).json()["data"]["jobId"]
    path = f"/api/v1/jobs/{job}/events"
    worker = threading.Thread(target=run_job, args=(fast, 4, 0.15))
    worker.start()
    try:
        _s, _h, first = asyncio.run(
            sse(
                fast.http.app,
                path,
                auth(fast, "editor"),
                stop=lambda frames: len(events_only(frames)) >= 3,
            )
        )
        seen = events_only(parse(first))
        last = seen[-1]["id"]
        # Reconnect with Last-Event-ID (it wins over afterSequence=0).
        _s, _h, rest = asyncio.run(
            sse(
                fast.http.app,
                path + "?afterSequence=0",
                [*auth(fast, "editor"), ("Last-Event-ID", last)],
            )
        )
    finally:
        worker.join()
    streamed = [json.loads(f["data"]) for f in seen + events_only(parse(rest))]
    polled = fast.http.get(path + "?limit=200", headers=fast.headers("editor")).json()["items"]
    sequences = [e["sequence"] for e in streamed]
    assert sequences == list(range(1, len(polled) + 1))  # gapless, no duplicate
    assert streamed == polled
    progress = [e["payload"]["progress"] for e in polled if e["type"] == "JobStateChanged"]
    assert progress == sorted(progress) and progress[-1] == 1
    # Polling from the stream's cursor sees exactly the same tail.
    tail = fast.http.get(f"{path}?afterSequence={last}", headers=fast.headers("editor")).json()
    assert tail["items"] == streamed[int(last) :]
    job_state = fast.http.get(f"/api/v1/jobs/{job}", headers=fast.headers("editor")).json()
    assert job_state["data"]["state"] == "succeeded" and job_state["data"]["progress"] == 1


def test_epic_017_superficie_open_stream_ends_at_the_maximum_duration(fast):
    project = fast.project(editor="editor")
    job = fast.create("editor", project).json()["data"]["jobId"]  # never runs
    started = time.monotonic()
    status, _h, body = asyncio.run(
        sse(fast.http.app, f"/api/v1/jobs/{job}/events", auth(fast, "editor"), budget=10)
    )
    elapsed = time.monotonic() - started
    frames = parse(body)
    assert status == 200 and 2 <= elapsed < 5
    assert len(events_only(frames)) == 1  # JobCreated
    assert sum("comment" in f for f in frames) >= 5  # heartbeats every 0.2 s


@pytest.mark.parametrize(
    ("who", "extra", "status", "code"),
    (
        (None, [], 401, "unauthorized"),
        ("estranho", [], 403, "forbidden"),
        ("editor", [("Last-Event-ID", "abc")], 422, "validation_failed"),
        ("editor", [("Last-Event-ID", "-1")], 422, "validation_failed"),
    ),
)
def test_epic_017_superficie_errors_answer_before_the_stream(fast, who, extra, status, code):
    project = fast.project(editor="editor")
    job = fast.create("editor", project).json()["data"]["jobId"]
    headers = (auth(fast, who) if who else []) + extra
    got, out, body = asyncio.run(sse(fast.http.app, f"/api/v1/jobs/{job}/events", headers))
    assert got == status and out["content-type"].startswith("application/problem+json")
    assert json.loads(body)["code"] == code


def test_epic_017_superficie_unknown_job_is_not_found(fast):
    got, _out, body = asyncio.run(
        sse(fast.http.app, f"/api/v1/jobs/{uuid.uuid4()}/events", auth(fast, "editor"))
    )
    assert got == 404 and json.loads(body)["code"] == "not_found"


def test_epic_017_superficie_viewer_follows_and_streams_hold_no_thread(steady):
    """Forty-five open streams, more than the 40 worker threads, leave threads free most
    of the time: a stream borrows one only while it queries, so another read still
    answers. Holding a thread per stream would keep the pool saturated."""
    from anyio.to_thread import current_default_thread_limiter

    project = steady.project(editor="editor", leitor="viewer")
    job = steady.create("editor", project).json()["data"]["jobId"]
    path = f"/api/v1/jobs/{job}/events"

    async def main():
        limiter, samples = current_default_thread_limiter(), []

        async def sample():
            while True:
                samples.append(limiter.borrowed_tokens)
                await asyncio.sleep(0.01)

        async def follow(delay):
            await asyncio.sleep(delay)
            return await sse(steady.http.app, path, auth(steady, "leitor"), budget=2.5)

        # Openings spread over one poll interval, as independent clients would be.
        streams = [asyncio.ensure_future(follow(i * 0.011)) for i in range(45)]
        await asyncio.sleep(1.0)  # every stream is open and polling
        sampler = asyncio.ensure_future(sample())
        await asyncio.sleep(0.8)
        probe = await sse(
            steady.http.app,
            path,
            auth(steady, "leitor"),
            stop=lambda frames: bool(events_only(frames)),
            budget=3,
        )
        results = await asyncio.gather(*streams)
        sampler.cancel()
        await asyncio.sleep(0)
        return limiter.total_tokens, samples, probe, results

    total, samples, probe, results = asyncio.run(main())
    saturated = sum(borrowed >= total for borrowed in samples) / len(samples)
    assert total == 40 and saturated < 0.5  # ~0 here; a thread held per stream: ~0.7+
    assert probe[0] == 200 and events_only(parse(probe[2]))
    assert all(status == 200 for status, _h, _b in results)
    assert all(len(events_only(parse(body))) == 1 for _s, _h, body in results)


def test_epic_017_superficie_polling_stays_json(fast):
    project = fast.project(editor="editor")
    job = fast.create("editor", project).json()["data"]["jobId"]
    response = fast.http.get(f"/api/v1/jobs/{job}/events", headers=fast.headers("editor"))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert [e["type"] for e in response.json()["items"]] == ["JobCreated"]
