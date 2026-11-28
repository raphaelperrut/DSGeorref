"""Server-Sent Events of a job, read from the persisted events (EPIC-017 Lote 2, #203).

REQ-WORKER-008 / ADR-012: the stream only replays `jobs.job_events` after a cursor, so
it and polling (`afterSequence`) see the same sequence and the client reconciles by
resuming from the last id it received. The stream never invents state:

- each event is one frame (`id` = sequence, `event` = type, `data` = the JobEvent);
- a comment frame is sent when nothing was sent for `heartbeat` seconds;
- it ends once the job is terminal and every event up to then was sent, or after
  `max_duration` seconds (the client reconnects with Last-Event-ID);
- if the authority fails it ends without a frame; the client reconciles by polling.

The job state is read before the events: when the state is terminal, every event of
the job is already committed, so an empty page after it means nothing is left.
Blocking reads run through `run` (a worker thread in the adapter); between reads the
stream waits with `sleep`, holding no thread.
"""

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from dsgeorref.contexts.job_orchestration.domain.jobs.model import JOB_TERMINAL, JobError

from .service import MAX_PAGE

Record = dict[str, Any]
Source = Callable[[int], tuple[str, list[Record]]]
Run = Callable[[Callable[[], tuple[str, list[Record]]]], Awaitable[tuple[str, list[Record]]]]


@dataclass(frozen=True)
class StreamProfile:
    poll_interval: float
    heartbeat: float
    max_duration: float

    @classmethod
    def load(cls, document: Record) -> "StreamProfile":
        values = tuple(
            document[name]
            for name in ("poll_interval_seconds", "heartbeat_seconds", "max_duration_seconds")
        )
        if any(type(v) not in (int, float) or not 0 < v <= 3600 for v in values):
            raise JobError("invalid_input")
        if not values[0] <= values[1] <= values[2]:
            raise JobError("invalid_input")
        return cls(*map(float, values))


def frame(event: Record) -> str:
    data = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
    return f"id: {event['sequence']}\nevent: {event['type']}\ndata: {data}\n\n"


HEARTBEAT = ": keepalive\n\n"


async def stream(
    source: Source,
    after: int,
    profile: StreamProfile,
    view: Callable[[Record], Record],
    *,
    run: Run,
    sleep: Callable[[float], Awaitable[None]],
    clock: Callable[[], float],
) -> AsyncIterator[str]:
    started = last_sent = clock()
    cursor = after
    while True:
        try:
            state, rows = await run(partial(source, cursor))
        except JobError:
            return  # fail closed: the client reconciles by polling
        for row in rows:
            cursor = row["sequence"]
            yield frame(view(row))
        now = clock()
        if rows:
            last_sent = now
        if state in JOB_TERMINAL and len(rows) < MAX_PAGE:
            return
        if now - started >= profile.max_duration:
            return
        if len(rows) == MAX_PAGE:
            continue  # more is waiting: read again at once
        if now - last_sent >= profile.heartbeat:
            last_sent = now
            yield HEARTBEAT
        await sleep(profile.poll_interval)
