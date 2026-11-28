"""STORY-0091 (#203): the SSE stream of a job, without HTTP or a database.

A scripted source and a fake clock drive `stream()`: frames follow the persisted
sequence, heartbeats fill silence, the stream ends at the terminal state, at the
maximum duration or when the authority fails, and it holds no thread between reads.
"""

import asyncio
import json

import pytest
from dsgeorref.contexts.job_orchestration.application.jobs.service import MAX_PAGE
from dsgeorref.contexts.job_orchestration.application.jobs.stream import (
    HEARTBEAT,
    StreamProfile,
    frame,
    stream,
)
from dsgeorref.contexts.job_orchestration.domain.jobs.model import JobError

PROFILE = StreamProfile(poll_interval=1, heartbeat=15, max_duration=300)


def event(sequence, kind="JobStateChanged"):
    return {"sequence": sequence, "type": kind, "payload": {"n": sequence}}


class Script:
    """Answers each read from a list of (state, events) and records the cursors asked."""

    def __init__(self, *answers):
        self.answers, self.cursors = list(answers), []

    def __call__(self, after):
        self.cursors.append(after)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        state, rows = answer
        return state, [row for row in rows if row["sequence"] > after]


class Clock:
    def __init__(self):
        self.now, self.reads, self.sleeps = 0.0, 0, []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    async def run(self, call):
        self.reads += 1
        return call()


def collect(source, after=0, profile=PROFILE, clock=None):
    clock = clock or Clock()

    async def main():
        frames = []
        async for item in stream(
            source, after, profile, lambda row: row, run=clock.run, sleep=clock.sleep, clock=clock
        ):
            frames.append(item)
        return frames

    return asyncio.run(main()), clock


def test_epic_017_execucao_frames_follow_the_sequence_until_terminal():
    source = Script(
        ("running", [event(1, "JobCreated"), event(2)]),
        ("running", [event(1), event(2), event(3)]),
        ("succeeded", [event(1), event(2), event(3), event(4)]),
    )
    frames, clock = collect(source)
    assert [f.split("\n")[0] for f in frames] == ["id: 1", "id: 2", "id: 3", "id: 4"]
    assert source.cursors == [0, 2, 3]  # each read continues from the last id sent
    first = frames[0].split("\n")
    assert first[1] == "event: JobCreated"
    assert json.loads(first[2].removeprefix("data: "))["sequence"] == 1
    assert frames[0].endswith("\n\n") and clock.sleeps == [1.0, 1.0]


def test_epic_017_execucao_resumes_after_the_cursor():
    frames, _clock = collect(Script(("failed", [event(1), event(2), event(3)])), after=2)
    assert frames == [frame(event(3))]


def test_epic_017_execucao_heartbeat_fills_silence():
    profile = StreamProfile(poll_interval=1, heartbeat=3, max_duration=10)
    frames, clock = collect(Script(("running", [])), profile=profile)
    assert frames.count(HEARTBEAT) == 3  # at 3, 6 and 9 seconds
    assert clock.now == 10  # and the stream ends at the maximum duration


def test_epic_017_execucao_ends_at_the_maximum_duration():
    profile = StreamProfile(poll_interval=1, heartbeat=15, max_duration=5)
    frames, clock = collect(Script(("running", [event(1)])), profile=profile)
    assert frames == [frame(event(1))] and clock.now == 5


def test_epic_017_execucao_authority_failure_closes_without_a_frame():
    source = Script(("running", [event(1)]), JobError("authority_unavailable"))
    frames, _clock = collect(source)
    assert frames == [frame(event(1))]  # nothing invented; the client polls to reconcile


def test_epic_017_execucao_a_full_page_is_read_again_at_once():
    page = [event(n) for n in range(1, MAX_PAGE + 1)]
    rest = [*page, event(MAX_PAGE + 1)]
    source = Script(("succeeded", page), ("succeeded", rest))
    frames, clock = collect(source)
    assert len(frames) == MAX_PAGE + 1 and clock.sleeps == []  # terminal, but more was waiting
    assert source.cursors == [0, MAX_PAGE]


def test_epic_017_execucao_threads_only_while_reading():
    """Every read goes through `run` (a worker thread in the adapter); waits do not."""
    profile = StreamProfile(poll_interval=1, heartbeat=15, max_duration=4)
    _frames, clock = collect(Script(("running", [])), profile=profile)
    assert clock.reads == 5 and clock.sleeps == [1.0] * 4


@pytest.mark.parametrize(
    "document",
    (
        {"poll_interval_seconds": 0, "heartbeat_seconds": 15, "max_duration_seconds": 300},
        {"poll_interval_seconds": 1, "heartbeat_seconds": 400, "max_duration_seconds": 300},
        {"poll_interval_seconds": 1, "heartbeat_seconds": 15, "max_duration_seconds": 4000},
        {"poll_interval_seconds": "1", "heartbeat_seconds": 15, "max_duration_seconds": 300},
        {"poll_interval_seconds": 1, "heartbeat_seconds": 15},
    ),
)
def test_untrusted_stream_profile_fails_closed(document):
    with pytest.raises((JobError, KeyError)):
        StreamProfile.load(document)
